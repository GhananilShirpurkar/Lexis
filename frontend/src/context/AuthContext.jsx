import React, { createContext, useState, useEffect, useContext, useCallback } from 'react';
import apiClient from '../api/client';

const AuthContext = createContext(null);

const TOKEN_STORAGE_KEY = 'lexis_access_token';

const isTokenExpired = (jwt) => {
  if (!jwt || typeof jwt !== 'string') return true;
  const parts = jwt.split('.');
  if (parts.length !== 3) return true;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
    const payload = JSON.parse(atob(padded));
    if (typeof payload.exp !== 'number') return false;
    return payload.exp * 1000 <= Date.now();
  } catch {
    return true;
  }
};

const getInitialToken = () => {
  const stored = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (!stored) return null;
  if (isTokenExpired(stored)) {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    return null;
  }
  return stored;
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(getInitialToken);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }, []);

  // Fetch the current user profile
  const fetchProfile = useCallback(async () => {
    try {
      const response = await apiClient.get('/auth/me');
      setUser(response.data);
    } catch (error) {
      if (error.response?.status !== 401) {
        console.error('Failed to fetch user profile:', error);
      }
      logout();
    } finally {
      setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    if (token && !isTokenExpired(token)) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
      fetchProfile();
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      if (token) setToken(null);
      setUser(null);
      setLoading(false);
    }
  }, [token, fetchProfile]);

  // Handle unauthorized response event from axios interceptor
  useEffect(() => {
    const handleUnauthorized = () => {
      logout();
    };

    window.addEventListener('auth-unauthorized', handleUnauthorized);
    return () => {
      window.removeEventListener('auth-unauthorized', handleUnauthorized);
    };
  }, [logout]);

  const login = async (email, password) => {
    const response = await apiClient.post('/auth/login', { email, password });
    const { access_token } = response.data;
    setToken(access_token);
    return response.data;
  };

  const register = async (email, password) => {
    const response = await apiClient.post('/auth/register', { email, password });
    const { access_token } = response.data;
    setToken(access_token);
    return response.data;
  };

  const refreshUser = async () => {
    try {
      const res = await apiClient.get('/auth/me');
      setUser(res.data);
      return res.data;
    } catch (err) {
      if (err.response?.status !== 401) {
        console.error('Failed to refresh user:', err);
      }
    }
  };

  return (
    <AuthContext.Provider value={{ user, token, loading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
