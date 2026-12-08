import { NextFunction, Request, Response } from 'express';
import jwt from 'jsonwebtoken';
import { env } from '../config/env.ts';
import { adminAuth } from '../config/firebaseAdmin.ts';

export interface AuthUser {
  id: string;
  email: string;
  displayName: string;
  role: 'planner' | 'analyst' | 'admin';
  provider: 'firebase' | 'jwt';
}

export interface AuthRequest extends Request {
  user?: AuthUser;
}

async function resolveUserFromHeader(authHeader?: string): Promise<AuthUser | null> {
  if (!authHeader || !authHeader.startsWith('Bearer ')) {
    return null;
  }
  const token = authHeader.slice('Bearer '.length).trim();
  if (!token) return null;

  // Try local JWT first if it's signed with our secret
  try {
    const decoded = jwt.verify(token, env.jwtSecret) as {
      sub: string;
      email: string;
      displayName: string;
      role: 'planner' | 'analyst' | 'admin';
    };
    return {
      id: decoded.sub,
      email: decoded.email,
      displayName: decoded.displayName,
      role: decoded.role || 'planner',
      provider: 'jwt',
    };
  } catch {
    // Fall back to Firebase ID token verification
  }

  try {
    const fbDecoded = await adminAuth.verifyIdToken(token);
    return {
      id: fbDecoded.uid,
      email: fbDecoded.email || `${fbDecoded.uid}@firebase.local`,
      displayName: fbDecoded.name || fbDecoded.email || 'Transit Planner',
      role: 'planner',
      provider: 'firebase',
    };
  } catch {
    return null;
  }
}

export async function optionalAuth(req: AuthRequest, _res: Response, next: NextFunction) {
  const user = await resolveUserFromHeader(req.headers.authorization);
  if (user) {
    req.user = user;
  }
  next();
}

export async function requireAuth(req: AuthRequest, res: Response, next: NextFunction) {
  const user = await resolveUserFromHeader(req.headers.authorization);
  if (!user) {
    return res.status(401).json({
      error: 'Authentication required. Please sign in to perform this action.',
    });
  }
  req.user = user;
  next();
}
