import React, { createContext, useContext, useEffect, useState } from 'react';
import { onAuthStateChanged, signInWithPopup, signOut, User as FirebaseUser } from 'firebase/auth';
import { doc, getDocFromServer, serverTimestamp, setDoc } from 'firebase/firestore';
import { api, setApiAuthToken } from '../lib/api';
import { auth, db, googleAuthProvider, handleFirestoreError, OperationType } from '../lib/firebase';

export interface AuthUser {
  id: string;
  email: string;
  displayName: string;
  role: 'planner' | 'analyst' | 'admin';
  provider: 'firebase' | 'jwt';
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  authModalOpen: boolean;
  setAuthModalOpen: (open: boolean) => void;
  loginWithGoogle: () => Promise<void>;
  loginWithEmail: (email: string, password: string) => Promise<void>;
  registerWithEmail: (email: string, password: string, displayName: string, role?: 'planner' | 'analyst') => Promise<void>;
  logout: () => Promise<void>;
  refreshToken: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

async function syncFirebaseProfile(fbUser: FirebaseUser) {
  const path = `users/${fbUser.uid}`;
  try {
    const ref = doc(db, 'users', fbUser.uid);
    const snap = await getDocFromServer(ref);
    if (!snap.exists()) {
      await setDoc(ref, {
        uid: fbUser.uid,
        email: fbUser.email || `${fbUser.uid}@firebase.local`,
        displayName: fbUser.displayName || fbUser.email || 'Transit Planner',
        role: 'planner',
        createdAt: serverTimestamp(),
        updatedAt: serverTimestamp(),
      });
    }
  } catch (err) {
    // Non-blocking if email not verified or offline; log via structured handler only on unexpected permission issues
    if (err instanceof Error && !err.message.includes('offline')) {
      try {
        handleFirestoreError(err, OperationType.WRITE, path);
      } catch {
        // Keep session active even if optional Firestore profile sync fails
      }
    }
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [authModalOpen, setAuthModalOpen] = useState(false);

  useEffect(() => {
    const unsub = onAuthStateChanged(auth, async (fbUser) => {
      if (fbUser) {
        const idToken = await fbUser.getIdToken();
        setApiAuthToken(idToken);
        setUser({
          id: fbUser.uid,
          email: fbUser.email || '',
          displayName: fbUser.displayName || fbUser.email || 'Transit Planner',
          role: 'planner',
          provider: 'firebase',
        });
        void syncFirebaseProfile(fbUser);
      } else {
        setUser((prev) => (prev?.provider === 'jwt' ? prev : null));
      }
      setLoading(false);
    });
    return () => unsub();
  }, []);

  const loginWithGoogle = async () => {
    const cred = await signInWithPopup(auth, googleAuthProvider);
    const idToken = await cred.user.getIdToken();
    setApiAuthToken(idToken);
    setUser({
      id: cred.user.uid,
      email: cred.user.email || '',
      displayName: cred.user.displayName || cred.user.email || 'Transit Planner',
      role: 'planner',
      provider: 'firebase',
    });
    await syncFirebaseProfile(cred.user);
    setAuthModalOpen(false);
  };

  const loginWithEmail = async (email: string, password: string) => {
    const { data } = await api.post('/auth/login', { email, password });
    setApiAuthToken(data.token);
    setUser({ ...data.user, provider: 'jwt' });
    setAuthModalOpen(false);
  };

  const registerWithEmail = async (
    email: string,
    password: string,
    displayName: string,
    role: 'planner' | 'analyst' = 'planner'
  ) => {
    const { data } = await api.post('/auth/register', { email, password, displayName, role });
    setApiAuthToken(data.token);
    setUser({ ...data.user, provider: 'jwt' });
    setAuthModalOpen(false);
  };

  const logout = async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      // ignore
    }
    if (auth.currentUser) {
      await signOut(auth);
    }
    setApiAuthToken(null);
    setUser(null);
  };

  const refreshToken = async () => {
    if (auth.currentUser) {
      const token = await auth.currentUser.getIdToken(true);
      setApiAuthToken(token);
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        authModalOpen,
        setAuthModalOpen,
        loginWithGoogle,
        loginWithEmail,
        registerWithEmail,
        logout,
        refreshToken,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
