import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { theme as antdTheme } from 'antd';

const STORAGE_KEY = 'pycollar-theme-mode';

function readInitialTheme() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return 'light';
}

const ThemeContext = createContext({
  themeMode: 'light',
  isDark: false,
  toggleTheme: () => {},
  setThemeMode: () => {},
});

export function ThemeProvider({ children }) {
  const [themeMode, setThemeMode] = useState(readInitialTheme);
  const isDark = themeMode === 'dark';

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', themeMode);
    document.documentElement.style.colorScheme = themeMode;
    try {
      localStorage.setItem(STORAGE_KEY, themeMode);
    } catch {
      // Ignore storage access errors.
    }
  }, [themeMode]);

  const toggleTheme = () => setThemeMode(prev => (prev === 'dark' ? 'light' : 'dark'));

  const antdConfig = useMemo(() => ({
    algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: isDark ? {
      colorPrimary: '#5b8cff',
      colorInfo: '#5b8cff',
      colorSuccess: '#2dd49f',
      colorWarning: '#f5a538',
      colorError: '#ff5c6a',
      colorBgLayout: '#0a0f1a',
      colorBgContainer: '#111827',
      colorBgElevated: '#161f31',
      colorBorder: '#293852',
      colorBorderSecondary: '#1e293d',
      colorText: '#eaf0fa',
      colorTextSecondary: '#a9b8cf',
      borderRadius: 10,
      fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
    } : {
      colorPrimary: '#3b6ef5',
      colorInfo: '#3b6ef5',
      colorSuccess: '#129c72',
      colorWarning: '#d98218',
      colorError: '#e03e4b',
      colorBgLayout: '#f3f6fb',
      colorBgContainer: '#ffffff',
      colorBgElevated: '#ffffff',
      colorBorder: '#d7e1ef',
      colorBorderSecondary: '#e6ecf5',
      colorText: '#142238',
      colorTextSecondary: '#4e607a',
      borderRadius: 10,
      fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
    },
    components: {
      Card: {
        borderRadiusLG: 14,
      },
      Button: {
        borderRadius: 9,
      },
      Table: {
        borderRadiusLG: 12,
      },
      Modal: {
        borderRadiusLG: 16,
      },
    },
  }), [isDark]);

  return (
    <ThemeContext.Provider value={{ themeMode, isDark, toggleTheme, setThemeMode, antdConfig }}>
      {children}
    </ThemeContext.Provider>
  );
}

export const useTheme = () => useContext(ThemeContext);
