import '@fontsource-variable/geist';
import '@fontsource/ibm-plex-mono/latin-400.css';
import '@fontsource/ibm-plex-mono/latin-500.css';
import './styles/app.css';
import './styles/experience.css';
import './styles/analysis.css';
import './styles/comparison.css';
import './styles/evaluation.css';
import './styles/review.css';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MotionConfig } from 'motion/react';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { App } from './App';

const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15_000, gcTime: 60_000 } } });

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={client}><MotionConfig reducedMotion="user">
    <BrowserRouter><App /></BrowserRouter>
  </MotionConfig></QueryClientProvider></StrictMode>,
);
