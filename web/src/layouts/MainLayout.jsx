import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Button, Layout, Menu, Spin, Tooltip } from 'antd';
import {
  BranchesOutlined,
  BulbOutlined,
  AimOutlined,
  CheckCircleOutlined,
  CodeOutlined,
  ExclamationCircleOutlined,
  FileTextOutlined,
  FormOutlined,
  FundOutlined,
  FundViewOutlined,
  HistoryOutlined,
  LineChartOutlined,
  LoadingOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  ReadOutlined,
  ScanOutlined,
  SlidersOutlined,
  SunOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useBacktest } from '../context/BacktestContext';
import { useTheme } from '../context/ThemeContext';
import './MainLayout.css';

const { Header, Content, Sider } = Layout;
const SimulatedMarketPage = lazy(() => import('../pages/SimulatedMarket'));

function LoadingPage() {
  return <div className="app-page-loading" role="status"><Spin size="small" />正在加载页面</div>;
}

const ROUTE_META = {
  '/blind-training': { key: '/blind-training', label: '盲盘训练' },
  '/backtest': { key: '/backtest', label: '策略回测' },
  '/tomorrow-strategy': { key: '/tomorrow-strategy', label: '明日策略' },
  '/symbol-scan': { key: '/symbol-scan', label: '品种扫描' },
  '/position-watch': { key: '/position-watch', label: '持仓跟踪' },
  '/year-cross': { key: '/year-cross', label: '回测图形' },
  '/dual-tf-cross-backtest': { key: '/dual-tf-cross-backtest', label: '60m+15m 交叉回测' },
  '/a-grade-backtest': { key: '/a-grade-backtest', label: 'A 级回测报告' },
  '/simulated-market': { key: '/simulated-market', label: '模拟交易盘面' },
  '/simulation-history': { key: '/simulation-history', label: '模拟记录' },
  '/history': { key: '/history', label: '回测记录' },
  '/logs': { key: '/logs', label: '交易日志' },
  '/backtest-notes': { key: '/backtest-notes', label: '回测心得' },
  '/candle-compare': { key: '/candle-compare', label: 'K线对比' },
  '/candle-assist': { key: '/candle-assist', label: 'K线辅助' },
  '/recent-news': { key: '/recent-news', label: '近期消息' },
  '/editor': { key: '/editor', label: '策略代码' },
};

const MainLayout = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { loading, activeRun } = useBacktest();
  const { isDark, toggleTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [simulationVisited, setSimulationVisited] = useState(false);

  const currentPath = location.pathname.replace(/\/$/, '') || '/backtest';
  const normalizedPath = currentPath.startsWith('/simulation-history')
    ? '/simulation-history'
    : currentPath;
  const activeRoute = ROUTE_META[normalizedPath] || ROUTE_META['/backtest'];
  const simulationActive = currentPath === '/simulated-market';
  useEffect(() => {
    if (simulationActive) setSimulationVisited(true);
  }, [simulationActive]);

  const menuItems = [
    {
      type: 'group',
      label: collapsed ? '' : '量化投研',
      children: [
        { key: '/backtest', icon: <SlidersOutlined />, label: '策略回测' },
        { key: '/position-watch', icon: <AimOutlined />, label: '持仓跟踪' },
        { key: '/year-cross', icon: <LineChartOutlined />, label: '回测图形' },
        { key: '/a-grade-backtest', icon: <TrophyOutlined />, label: 'A 级回测报告' },
        { key: '/tomorrow-strategy', icon: <BulbOutlined />, label: '明日策略' },
        { key: '/symbol-scan', icon: <ScanOutlined />, label: '品种扫描' },
        { key: '/dual-tf-cross-backtest', icon: <BranchesOutlined />, label: '60m+15m 交叉回测' },
      ],
    },
    {
      type: 'group',
      label: collapsed ? '' : '模拟交易',
      children: [
        { key: '/simulated-market', icon: <FundViewOutlined />, label: '模拟交易盘面' },
        { key: '/blind-training', icon: <AimOutlined />, label: '盲盘训练' },
        { key: '/simulation-history', icon: <HistoryOutlined />, label: '模拟记录' },
      ],
    },
    {
      type: 'group',
      label: collapsed ? '' : '档案与复盘',
      children: [
        { key: '/history', icon: <HistoryOutlined />, label: '回测记录' },
        { key: '/logs', icon: <FileTextOutlined />, label: '交易日志' },
        { key: '/backtest-notes', icon: <FormOutlined />, label: '回测心得' },
      ],
    },
    {
      type: 'group',
      label: collapsed ? '' : '形态与资讯',
      children: [
        { key: '/candle-compare', icon: <FundViewOutlined />, label: 'K线对比' },
        { key: '/candle-assist', icon: <LineChartOutlined />, label: 'K线辅助' },
        { key: '/recent-news', icon: <ReadOutlined />, label: '近期消息' },
      ],
    },
    {
      type: 'group',
      label: collapsed ? '' : '源码预览',
      children: [{ key: '/editor', icon: <CodeOutlined />, label: '策略代码' }],
    },
  ];

  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <div className="app-header-left">
          <Button
            type="text"
            aria-label={collapsed ? '展开侧边栏' : '收起侧边栏'}
            icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={() => setCollapsed(prev => !prev)}
            style={{ color: 'var(--text-secondary)' }}
          />
          <div className="app-brand" onClick={() => navigate('/backtest')}>
            <span className="app-brand-mark">
              <FundOutlined />
            </span>
            <div>
              <div className="app-brand-title">pycollar</div>
              <div className="app-brand-sub">AI Quant Studio</div>
            </div>
          </div>
          <span className="app-header-divider" />
          <span className="app-route-pill">{activeRoute.label}</span>
        </div>

        <div className="app-header-right">
          {activeRun && currentPath !== '/backtest' && (
            <Button
              size="small"
              type="primary"
              ghost
              onClick={() => navigate('/backtest')}
              icon={
                loading ? (
                  <LoadingOutlined spin />
                ) : activeRun.failed || activeRun.status === 'failed' ? (
                  <ExclamationCircleOutlined />
                ) : (
                  <CheckCircleOutlined />
                )
              }
            >
              {loading
                ? `回测中 ${activeRun.completed}/${activeRun.total}`
                : activeRun.status === 'failed'
                  ? '回测失败'
                  : activeRun.failed
                    ? '部分失败'
                    : '回测已完成'}
              {' · 查看'}
            </Button>
          )}
          <Tooltip title={isDark ? '切换到浅色模式' : '切换到深色终端模式'}>
            <Button
              className="app-theme-toggle"
              aria-label="切换浅色或深色主题"
              icon={isDark ? <SunOutlined /> : <MoonOutlined />}
              onClick={toggleTheme}
            >
              {isDark ? '浅色' : '深色'}
            </Button>
          </Tooltip>
        </div>
      </Header>
      <Layout className="app-body">
        <Sider
          width={216}
          collapsedWidth={68}
          collapsed={collapsed}
          className="app-sider"
          theme={isDark ? 'dark' : 'light'}
        >
          <Menu
            mode="inline"
            selectedKeys={[activeRoute.key]}
            theme={isDark ? 'dark' : 'light'}
            onSelect={({ key }) => navigate(key)}
            items={menuItems}
          />
        </Sider>
        <Content className="app-content">
          {(simulationVisited || simulationActive) && <div hidden={!simulationActive}>
            <Suspense fallback={<LoadingPage />}>
              <SimulatedMarketPage active={simulationActive} />
            </Suspense>
          </div>}
          {!simulationActive && <Suspense fallback={<LoadingPage />}><Outlet /></Suspense>}
        </Content>
      </Layout>
    </Layout>
  );
};

export default MainLayout;
