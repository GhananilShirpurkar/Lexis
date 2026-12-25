import React, { createContext, useState, useEffect, useContext } from 'react';
import apiClient from '../api/client';
import { useAuth } from './AuthContext';

const ThemeContext = createContext(null);

export const ThemeProvider = ({ children }) => {
  const { user } = useAuth();
  const [theme, setThemeState] = useState(() => {
    return localStorage.getItem('lexis-theme') || 'system';
  });

  // Apply class to document element
  const applyTheme = (themeName) => {
    const isDark =
      themeName === 'dark' ||
      (themeName === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
    document.documentElement.classList.toggle('dark', isDark);
  };

  const setTheme = async (newTheme, syncToBackend = true) => {
    setThemeState(newTheme);
    localStorage.setItem('lexis-theme', newTheme);
    applyTheme(newTheme);

    // Persist to backend only when authenticated
    if (syncToBackend && user) {
      try {
        // First fetch current settings to prevent overwriting other fields
        const getRes = await apiClient.get('/users/me/settings');
        const currentSettings = getRes.data;
        await apiClient.patch('/users/me/settings', {
          ...currentSettings,
          theme: newTheme
        });
      } catch (err) {
        if (err.response?.status !== 401) {
          console.error('Failed to sync theme preference to backend:', err);
        }
      }
    }
  };

  // Listen to system preference changes
  useEffect(() => {
    applyTheme(theme);

    if (theme !== 'system') return;
    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const handleChange = () => {
      applyTheme('system');
    };
    
    mediaQuery.addEventListener('change', handleChange);
    return () => mediaQuery.removeEventListener('change', handleChange);
  }, [theme]);

  // Sync theme from backend only after authentication is verified
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return;

    let cancelled = false;
    const fetchBackendTheme = async () => {
      try {
        const res = await apiClient.get('/users/me/settings');
        if (cancelled) return;
        const backendTheme = res.data?.theme;
        if (backendTheme) {
          setThemeState((prev) => {
            if (prev === backendTheme) return prev;
            localStorage.setItem('lexis-theme', backendTheme);
            applyTheme(backendTheme);
            return backendTheme;
          });
        }
      } catch (err) {
        if (!cancelled && err.response?.status !== 401) {
          console.error('Failed to fetch backend theme settings:', err);
        }
      }
    };

    fetchBackendTheme();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  return (
    <ThemeContext.Provider value={{ theme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
};

export const useTheme = () => {
  const context = useContext(ThemeContext);
  if (!context) {
    throw new Error('useTheme must be used within a ThemeProvider');
  }
  return context;
};
