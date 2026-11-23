import React from 'react';
import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { RouterProvider } from 'react-router-dom';
import router from './router';
import { BacktestProvider } from './context/BacktestContext';
import { ThemeProvider, useTheme } from './context/ThemeContext';
import './styles/tokens.css';
import './App.css';

const ThemedAppShell = () => {
  const { antdConfig } = useTheme();
  return (
    <ConfigProvider locale={zhCN} theme={antdConfig}>
      <BacktestProvider>
        <RouterProvider router={router} />
      </BacktestProvider>
    </ConfigProvider>
  );
};

const App = () => (
  <ThemeProvider>
    <ThemedAppShell />
  </ThemeProvider>
);

export default App;
