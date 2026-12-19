from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.evaluation import (
    BankEvaluationList,
    ConfusionMatrixResponse,
    CurvesResponse,
    EvaluationStatus,
    EvaluationSummary,
    FalsePositiveBreakdown,
    OptimalThreshold,
    PatternList,
    RingEvaluation,
    ThresholdEvaluation,
    ThresholdSweep,
    ViewComparison,
    VisibilityMode,
)
from app.services import evaluation_service as ev
from app.services.comparison_context import ComparisonContext
from app.services.detection_result_service import threshold_or_default

router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])

SIM_HELP = "Optional guard: must equal the active simulation, otherwise 409 simulation_mismatch."
THRESHOLD_HELP = ("Evaluation threshold (0-100, decimals allowed). Defaults to FIN06_DETECTION_THRESHOLD. "
                  "Independent of the operational alert threshold.")
MODE_HELP = "shared (default) or single_bank (each account scored by its own bank's run)."
BANK_HELP = "Only this bank's accounts."


def _threshold(threshold: float | None = Query(None, ge=0, le=100, description=THRESHOLD_HELP)) -> float:
    return threshold_or_default(threshold)


def _context(simulation_id: str | None = Query(None, max_length=64, description=SIM_HELP),
             db: Session = Depends(get_db)) -> ComparisonContext:
    return ev.resolve(db, simulation_id)


@router.get("/status", response_model=EvaluationStatus)
def evaluation_status(ctx: ComparisonContext = Depends(_context), db: Session = Depends(get_db)):
    """Readiness, the detection runs evaluated and any missing prerequisites."""
    return ev.status(db, ctx)


@router.get("/summary", response_model=EvaluationSummary)
def evaluation_summary(visibility_mode: VisibilityMode = Query("shared", description=MODE_HELP),
                       bank_id: str | None = Query(None, description=BANK_HELP),
                       ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                       db: Session = Depends(get_db)):
    """Confusion matrix, classification and ranking metrics and ring results for one view."""
    return ev.summary(db, ctx, visibility_mode, threshold, bank_id)


@router.get("/confusion-matrix", response_model=ConfusionMatrixResponse)
def evaluation_confusion_matrix(visibility_mode: VisibilityMode = Query("shared", description=MODE_HELP),
                                bank_id: str | None = Query(None, description=BANK_HELP),
                                ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                                db: Session = Depends(get_db)):
    return ev.confusion_matrix(db, ctx, visibility_mode, threshold, bank_id)


@router.get("/threshold", response_model=ThresholdEvaluation)
def evaluation_at_threshold(visibility_mode: VisibilityMode = Query("shared", description=MODE_HELP),
                            bank_id: str | None = Query(None, description=BANK_HELP),
                            ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                            db: Session = Depends(get_db)):
    """Metrics recalculated from stored scores at the requested threshold (for the slider)."""
    return ev.at_threshold(db, ctx, visibility_mode, threshold, bank_id)


@router.get("/threshold-sweep", response_model=ThresholdSweep)
def evaluation_threshold_sweep(visibility_mode: VisibilityMode = Query("shared", description=MODE_HELP),
                               bank_id: str | None = Query(None, description=BANK_HELP),
                               step: float = Query(1.0, ge=0.1, le=50, description="Threshold step (0-100 grid)"),
                               ctx: ComparisonContext = Depends(_context), db: Session = Depends(get_db)):
    """Metrics for every threshold on the 0-100 grid, in one response."""
    return ev.threshold_sweep(db, ctx, visibility_mode, step, bank_id)


@router.get("/optimal-threshold", response_model=OptimalThreshold)
def evaluation_optimal_threshold(
    visibility_mode: VisibilityMode = Query("shared", description=MODE_HELP),
    min_precision: float = Query(0.5, ge=0, le=1, description="Precision floor for the max-recall criterion"),
    min_recall: float = Query(0.5, ge=0, le=1, description="Recall floor for the max-precision criterion"),
    fp_cost: float = Query(1.0, ge=0, le=1000, description="Cost of one false positive"),
    fn_cost: float = Query(5.0, ge=0, le=1000, description="Cost of one false negative"),
    step: float = Query(1.0, ge=0.1, le=50),
    validation_simulation_id: str | None = Query(
        None, max_length=64, description="Independent simulation to select thresholds on (default: newest usable)"),
    ctx: ComparisonContext = Depends(_context), db: Session = Depends(get_db),
):
    """Candidate thresholds. Exploratory unless an independent validation simulation exists.
    Never applied automatically."""
    return ev.optimal_threshold(db, ctx, visibility_mode, min_precision=min_precision, min_recall=min_recall,
                                fp_cost=fp_cost, fn_cost=fn_cost, step=step,
                                validation_simulation_id=validation_simulation_id)


@router.get("/comparison", response_model=ViewComparison)
def evaluation_comparison(bank_id: str | None = Query(None, description=BANK_HELP),
                          ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                          db: Session = Depends(get_db)):
    """Single-bank baseline and shared view on the same accounts, with differences."""
    return ev.comparison(db, ctx, threshold, bank_id)


@router.get("/false-positives", response_model=FalsePositiveBreakdown)
def evaluation_false_positives(bank_id: str | None = Query(None, description=BANK_HELP),
                               top_reasons: int = Query(5, ge=1, le=13),
                               ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                               db: Session = Depends(get_db)):
    """False positives among legitimate accounts, by account type, in both views."""
    return ev.false_positives(db, ctx, threshold, bank_id, top_reasons)


@router.get("/patterns", response_model=PatternList)
def evaluation_patterns(bank_id: str | None = Query(None, description=BANK_HELP),
                        ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                        db: Session = Depends(get_db)):
    return ev.patterns(db, ctx, threshold, bank_id)


@router.get("/rings", response_model=RingEvaluation)
def evaluation_rings(bank_id: str | None = Query(None, description="Only rings with a member at this bank"),
                     ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                     db: Session = Depends(get_db)):
    return ev.rings(db, ctx, threshold, bank_id)


@router.get("/curves", response_model=CurvesResponse)
def evaluation_curves(bank_id: str | None = Query(None, description=BANK_HELP),
                      ctx: ComparisonContext = Depends(_context), db: Session = Depends(get_db)):
    """ROC and precision-recall curves from continuous scores, both views."""
    return ev.curves(db, ctx, bank_id)


@router.get("/banks", response_model=BankEvaluationList)
def evaluation_banks(bank_id: str | None = Query(None, description=BANK_HELP),
                     ctx: ComparisonContext = Depends(_context), threshold: float = Depends(_threshold),
                     db: Session = Depends(get_db)):
    return ev.banks(db, ctx, threshold, bank_id)
