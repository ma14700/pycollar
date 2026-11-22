import React from 'react';
import { Button, Layout, Menu } from 'antd';
import { 
  DashboardOutlined, 
  LineChartOutlined, 
  CodeOutlined, 
  FileTextOutlined, 
  HistoryOutlined,
  BulbOutlined,
  FundViewOutlined,
  ReadOutlined,
  ScanOutlined,
  LoadingOutlined,
  CheckCircleOutlined,
  ExclamationCircleOutlined
} from '@ant-design/icons';
import { Outlet, useNavigate, useLocation } from 'react-router-dom';
import { useBacktest } from '../context/BacktestContext';

const { Header, Content, Sider } = Layout;

const MainLayout = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { loading, activeRun } = useBacktest();

  // 映射路径到 Menu Key
  const getSelectedKey = () => {
    const path = location.pathname;
    if (path === '/' || path === '/backtest') return '1';
    if (path === '/tomorrow-strategy') return '5';
    if (path === '/symbol-scan') return '8';
    if (path === '/editor') return '2';
    if (path === '/logs') return '3';
    if (path === '/history') return '4';
    if (path === '/candle-compare') return '6';
    if (path === '/candle-assist') return '9';
    if (path === '/simulated-market') return '10';
    if (path === '/simulation-history' || path.startsWith('/simulation-history/')) return '11';
    if (path === '/recent-news') return '7';
    return '1';
  };

  const handleMenuSelect = ({ key }) => {
    switch (key) {
      case '1':
        navigate('/backtest');
        break;
      case '2':
        navigate('/editor');
        break;
      case '3':
        navigate('/logs');
        break;
      case '4':
        navigate('/history');
        break;
      case '5':
        navigate('/tomorrow-strategy');
        break;
      case '6':
        navigate('/candle-compare');
        break;
      case '7':
        navigate('/recent-news');
        break;
      case '8':
        navigate('/symbol-scan');
        break;
      case '9':
        navigate('/candle-assist');
        break;
      case '10':
        navigate('/simulated-market');
        break;
      case '11':
        navigate('/simulation-history');
        break;
      default:
        navigate('/backtest');
    }
  };

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Header style={{ 
        background: 'linear-gradient(90deg, #001529 0%, #003a8c 100%)', 
        padding: '0 24px', 
        color: 'white', 
        display: 'flex', 
        alignItems: 'center', 
        boxShadow: '0 2px 8px rgba(0,0,0,0.15)',
        zIndex: 10,
        height: '64px'
      }}>
        <DashboardOutlined style={{ fontSize: '24px', marginRight: '12px', color: '#1890ff' }} />
        <div style={{ fontSize: '20px', fontWeight: 'bold', letterSpacing: '1px' }}>
          AI 量化策略回测平台
        </div>
        {activeRun && location.pathname !== '/backtest' && <Button type="text"
            onClick={() => navigate('/backtest')}
            icon={loading ? <LoadingOutlined spin /> : activeRun.failed || activeRun.status === 'failed' ? <ExclamationCircleOutlined /> : <CheckCircleOutlined />}
            style={{ marginLeft: 'auto', color: 'white', background: 'rgba(255,255,255,.12)' }}>
            {loading ? `回测中 ${activeRun.completed}/${activeRun.total}` : activeRun.status === 'failed' ? '回测失败' : activeRun.failed ? '回测完成（部分失败）' : '回测已完成'} · 返回查看
        </Button>}
      </Header>
      <Content style={{ padding: '0', backgroundColor: '#f0f2f5', overflow: 'hidden' }}>
        <Layout style={{ height: 'calc(100vh - 64px)', background: '#f0f2f5' }}>
            <Sider width={220} style={{ background: '#001529', height: '100%', overflowY: 'auto' }}>
                <Menu
                    mode="inline"
                    selectedKeys={[getSelectedKey()]}
                    style={{ height: '100%', borderRight: 0 }}
                    theme="dark"
                    onSelect={handleMenuSelect}
                    items={[
                        { key: '1', icon: <LineChartOutlined />, label: '策略回测' },
                        { key: '5', icon: <BulbOutlined />, label: '明日策略' },
                        { key: '8', icon: <ScanOutlined />, label: '品种扫描' },
                        { key: '2', icon: <CodeOutlined />, label: '策略代码' },
                        { key: '3', icon: <FileTextOutlined />, label: '交易日志' },
                        { key: '4', icon: <HistoryOutlined />, label: '回测记录' },
                        { key: '6', icon: <FundViewOutlined />, label: 'K线对比' },
                        { key: '9', icon: <LineChartOutlined />, label: 'K线辅助' },
                        { key: '10', icon: <FundViewOutlined />, label: '模拟交易盘面' },
                        { key: '11', icon: <HistoryOutlined />, label: '模拟记录' },
                        { key: '7', icon: <ReadOutlined />, label: '近期消息' }
                    ]}
                />
            </Sider>
            <Content style={{ height: '100%', overflowY: 'auto', backgroundColor: '#f0f2f5' }}>
                <Outlet />
            </Content>
        </Layout>
      </Content>
    </Layout>
  );
};

export default MainLayout;
