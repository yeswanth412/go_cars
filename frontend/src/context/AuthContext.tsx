import React, { createContext, useContext, useEffect, useState } from 'react';
import {
  getCurrentUser,
  login as apiLogin,
  register as apiRegister,
  switchRole as apiSwitchRole,
  verifyEmailOtp as apiVerifyEmailOtp,
} from '../api/auth';
import type { AuthContextType, LoginCredentials, RegisterData, User } from '../types/auth';

/**
 * Constant storage key for JWT Bearer token.
 */
const TOKEN_STORAGE_KEY = 'gocars_token';

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_STORAGE_KEY));
  const [isLoading, setIsLoading] = useState<boolean>(true);

  // Restore authenticated session on application mount
  useEffect(() => {
    let isMounted = true;

    async function initSession() {
      const storedToken = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (!storedToken) {
        if (isMounted) {
          setUser(null);
          setToken(null);
          setIsLoading(false);
        }
        return;
      }

      try {
        const currentUser = await getCurrentUser();
        if (isMounted) {
          setUser(currentUser);
          setToken(storedToken);
        }
      } catch (err) {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        if (isMounted) {
          setUser(null);
          setToken(null);
        }
      } finally {
        if (isMounted) {
          setIsLoading(false);
        }
      }
    }

    initSession();

    return () => {
      isMounted = false;
    };
  }, []);

  const login = async (credentials: LoginCredentials): Promise<User> => {
    setIsLoading(true);
    try {
      const authData = await apiLogin(credentials);
      localStorage.setItem(TOKEN_STORAGE_KEY, authData.access_token);
      setToken(authData.access_token);
      setUser(authData.user);
      return authData.user;
    } finally {
      setIsLoading(false);
    }
  };

  const loginWithOtp = async (email: string, otp: string, role?: string): Promise<User> => {
    setIsLoading(true);
    try {
      const authData = await apiVerifyEmailOtp(email, otp, role);
      localStorage.setItem(TOKEN_STORAGE_KEY, authData.access_token);
      setToken(authData.access_token);
      setUser(authData.user);
      return authData.user;
    } finally {
      setIsLoading(false);
    }
  };

  const register = async (data: RegisterData): Promise<User> => {
    setIsLoading(true);
    try {
      const authData = await apiRegister(data);
      localStorage.setItem(TOKEN_STORAGE_KEY, authData.access_token);
      setToken(authData.access_token);
      setUser(authData.user);
      return authData.user;
    } finally {
      setIsLoading(false);
    }
  };

  const switchRole = async (targetRole: string): Promise<User> => {
    setIsLoading(true);
    try {
      const authData = await apiSwitchRole(targetRole);
      localStorage.setItem(TOKEN_STORAGE_KEY, authData.access_token);
      setToken(authData.access_token);
      setUser(authData.user);
      return authData.user;
    } finally {
      setIsLoading(false);
    }
  };

  const logout = (): void => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  };

  const refreshUser = async (): Promise<User | null> => {
    try {
      const updatedUser = await getCurrentUser();
      setUser(updatedUser);
      return updatedUser;
    } catch {
      return null;
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isAuthenticated: !!user && !!token,
        isLoading,
        login,
        loginWithOtp,
        register,
        switchRole,
        logout,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export default AuthContext;
