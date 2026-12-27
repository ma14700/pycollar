import React, { lazy } from 'react';
import { createBrowserRouter, Navigate } from 'react-router-dom';
import MainLayout from '../layouts/MainLayout';

const PositionWatch = lazy(() => import('../pages/PositionWatch'));
const YearCross = lazy(() => import('../pages/YearCross'));
const BacktestPage = lazy(() => import('../pages/Backtest'));
const BlindTraining = lazy(() => import('../pages/BlindTraining'));
const EditorPage = lazy(() => import('../pages/Editor'));
const LogsPage = lazy(() => import('../pages/Logs'));
const HistoryPage = lazy(() => import('../pages/History'));
const TomorrowStrategyPage = lazy(() => import('../pages/TomorrowStrategy'));
const CandleComparePage = lazy(() => import('../pages/CandleCompare'));
const CandleAssistPage = lazy(() => import('../pages/CandleAssist'));
const SimulationHistoryPage = lazy(() => import('../pages/SimulationHistory'));
const SimulationHistoryDetailPage = lazy(() => import('../pages/SimulationHistory').then(module => ({ default: module.SimulationHistoryDetailPage })));
const RecentNewsPage = lazy(() => import('../pages/RecentNews'));
const SymbolScanPage = lazy(() => import('../pages/SymbolScan'));
const DualTfCrossBacktestPage = lazy(() => import('../pages/DualTfCrossBacktest'));
const AGradeBacktestPage = lazy(() => import('../pages/AGradeBacktest'));
const BacktestNotesPage = lazy(() => import('../pages/BacktestNotes'));

const router = createBrowserRouter([
  {
    path: '/',
    element: <MainLayout />,
    children: [
      { path: 'blind-training', element: <BlindTraining /> },
      {
        path: '/',
        element: <Navigate to="/backtest" replace />,
      },
      {
        path: 'backtest',
        element: <BacktestPage />,
      },
      {
        path: 'tomorrow-strategy',
        element: <TomorrowStrategyPage />,
      },
      {
        path: 'symbol-scan',
        element: <SymbolScanPage />,
      },
      {
        path: 'dual-tf-cross-backtest',
        element: <DualTfCrossBacktestPage />,
      },
      {
        path: 'a-grade-backtest',
        element: <AGradeBacktestPage />,
      },
      {
        path: 'editor',
        element: <EditorPage />,
      },
      {
        path: 'logs',
        element: <LogsPage />,
      },
      {
        path: 'backtest-notes',
        element: <BacktestNotesPage />,
      },
      {
        path: 'history',
        element: <HistoryPage />,
      },
      {
        path: 'candle-compare',
        element: <CandleComparePage />,
      },
      {
        path: 'candle-assist',
        element: <CandleAssistPage />,
      },
      { path: 'position-watch', element: <PositionWatch /> },
      { path: 'year-cross', element: <YearCross /> },
      { path: 'simulated-market', element: null },
      {
        path: 'simulation-history',
        element: <SimulationHistoryPage />,
        children: [{ path: ':recordId', element: <SimulationHistoryDetailPage /> }],
      },
      {
        path: 'recent-news',
        element: <RecentNewsPage />,
      },
    ],
  },
]);

export default router;
