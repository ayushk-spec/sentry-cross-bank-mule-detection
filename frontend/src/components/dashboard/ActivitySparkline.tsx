import { Area, AreaChart } from 'recharts';
import type { ActivityPoint } from '../../types/fin06';

export default function ActivitySparkline({ activity }: { activity: ActivityPoint[] }) {
  return <div className="sparkline" role="img" aria-label="Transaction activity over the simulation period">
    <AreaChart width={69} height={28} data={activity} accessibilityLayer={false} margin={{ top: 2, right: 1, bottom: 0, left: 1 }}>
      <Area dataKey="count" type="monotone" stroke="var(--primary)" fill="var(--chart-fill)" strokeWidth={1.35} isAnimationActive={false} />
    </AreaChart>
  </div>;
}
