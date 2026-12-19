import { ArrowDownRight } from 'lucide-react';
import { motion } from 'motion/react';
import { useEffect } from 'react';
import { Link, matchPath, NavLink, Outlet, useLocation } from 'react-router';
import { PRODUCT_NAME } from './navigation';

/** One highlight shared by all links: it slides to whichever page is current. */
function NavPill() {
  return <motion.span layoutId="nav-pill" className="experience-nav-pill" aria-hidden="true"
    transition={{ duration: 0.56, ease: [0.22, 1, 0.36, 1] }} />;
}

function NavItem({ to, label }: { to: string; label: string }) {
  return <NavLink to={to} className="experience-home">
    {({ isActive }) => <>{isActive && <NavPill />}<span className="experience-nav-label">{label}</span></>}
  </NavLink>;
}

export function AppShell() {
  const { hash, pathname, key, state } = useLocation();
  const dashboard = matchPath('/dashboard', pathname) !== null;
  const investigating = pathname.startsWith('/investigation/');
  // Investigation pages carry the heatmap or comparison view they came from, so the top links return to it.
  const heatmap = typeof state?.heatmap === 'string' && state.heatmap.startsWith('/heatmap') ? state.heatmap : '/heatmap';
  const comparison = typeof state?.comparison === 'string' && state.comparison.startsWith('/comparison') ? state.comparison : '/comparison';

  useEffect(() => {
    if (hash === '#generator') {
      const section = document.getElementById('generator');
      const motion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      section?.scrollIntoView({ behavior: motion ? 'instant' : 'smooth' });
      section?.focus({ preventScroll: true });
    }
  }, [hash, key]);

  useEffect(() => {
    if (!hash && pathname !== '/heatmap') window.scrollTo({ top: 0, behavior: 'instant' });
  }, [hash, pathname]);

  return <div className="experience-shell">
    <a className="experience-skip" href="#main-content">Skip to content</a>
    <header className="experience-header">
      <div className="experience-header-inner experience-width">
        <Link to="/dashboard" className="brand" aria-label={`${PRODUCT_NAME} dashboard`}>
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span><span className="brand-name">{PRODUCT_NAME}</span>
        </Link>
        <nav aria-label="Main navigation">
          <NavItem to="/dashboard" label="Overview" />
          <NavItem to={heatmap} label="Risk Heatmap" />
          <NavItem to={comparison} label="Cross-Bank Comparison" />
          <NavItem to="/evaluation" label="Evaluation" />
          <NavItem to="/audit" label="Audit Log" />
          {investigating && <span className="experience-home experience-nav-current" aria-current="page"><NavPill /><span className="experience-nav-label">Investigation</span></span>}
          {dashboard && <Link to="/dashboard#generator" className="experience-generator-link">Generator <ArrowDownRight size={14} aria-hidden="true" /></Link>}
        </nav>
      </div>
    </header>
    <main id="main-content" tabIndex={-1}><div key={pathname} className="page-enter"><Outlet /></div></main>
  </div>;
}
