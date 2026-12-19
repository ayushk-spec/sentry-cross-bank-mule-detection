import { ArrowLeftRight, ClipboardList, Gauge, LayoutDashboard, Network } from 'lucide-react';

export const PRODUCT_NAME = 'SENTRY';

export const NAVIGATION = [
  { to: '/dashboard', label: 'Overview', icon: LayoutDashboard },
  { to: '/investigation', label: 'Investigation', icon: Network },
  { to: '/comparison', label: 'Cross-Bank Comparison', icon: ArrowLeftRight },
  { to: '/evaluation', label: 'Evaluation', icon: Gauge },
  { to: '/audit', label: 'Audit Log', icon: ClipboardList },
];
