import React from 'react';
import { createBrowserRouter, Navigate } from 'react-router-dom';
import MainLayout from '../layouts/MainLayout';
import BacktestPage from '../pages/Backtest';
import EditorPage from '../pages/Editor';
import LogsPage from '../pages/Logs';
import HistoryPage from '../pages/History';
import TomorrowStrategyPage from '../pages/TomorrowStrategy';
import CandleComparePage from '../pages/CandleCompare';
import CandleAssistPage from '../pages/CandleAssist';
import SimulatedMarketPage from '../pages/SimulatedMarket';
import SimulationHistoryPage, { SimulationHistoryDetailPage } from '../pages/SimulationHistory';
import RecentNewsPage from '../pages/RecentNews';
import SymbolScanPage from '../pages/SymbolScan';
import AGradeBacktestPage from '../pages/AGradeBacktest';
import BacktestNotesPage from '../pages/BacktestNotes';

const router = createBrowserRouter([
  {
    path: '/',
    element: <MainLayout />,
    children: [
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
      { path: 'simulated-market', element: <SimulatedMarketPage /> },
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
