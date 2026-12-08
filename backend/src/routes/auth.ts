import crypto from 'crypto';
import bcrypt from 'bcryptjs';
import { Router } from 'express';
import jwt from 'jsonwebtoken';
import { env } from '../config/env.ts';
import { AuthRequest, requireAuth } from '../middleware/auth.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { store } from '../repositories/store.ts';
import { loginSchema, registerSchema } from '../validators/schemas.ts';

export const authRouter = Router();

authRouter.post('/register', async (req, res, next) => {
  try {
    const body = registerSchema.parse(req.body);
    const emailLower = body.email.toLowerCase();
    const users = store.getUsers();
    if (users.some((u) => u.email.toLowerCase() === emailLower)) {
      throw new HttpError(409, 'An account with this email already exists.');
    }
    const passwordHash = await bcrypt.hash(body.password, 10);
    const newUser = {
      id: `usr_${crypto.randomUUID().slice(0, 12)}`,
      email: emailLower,
      displayName: body.displayName.trim(),
      passwordHash,
      role: body.role,
      createdAt: new Date().toISOString(),
    };
    users.push(newUser);
    store.saveUsers(users);

    const token = jwt.sign(
      {
        sub: newUser.id,
        email: newUser.email,
        displayName: newUser.displayName,
        role: newUser.role,
      },
      env.jwtSecret,
      { expiresIn: '12h' }
    );

    res.status(201).json({
      token,
      user: {
        id: newUser.id,
        email: newUser.email,
        displayName: newUser.displayName,
        role: newUser.role,
      },
    });
  } catch (err) {
    next(err);
  }
});

authRouter.post('/login', async (req, res, next) => {
  try {
    const body = loginSchema.parse(req.body);
    const emailLower = body.email.toLowerCase();
    const user = store.getUsers().find((u) => u.email.toLowerCase() === emailLower);
    if (!user) {
      throw new HttpError(401, 'Invalid email or password.');
    }
    const valid = await bcrypt.compare(body.password, user.passwordHash);
    if (!valid) {
      throw new HttpError(401, 'Invalid email or password.');
    }
    const token = jwt.sign(
      {
        sub: user.id,
        email: user.email,
        displayName: user.displayName,
        role: user.role,
      },
      env.jwtSecret,
      { expiresIn: '12h' }
    );
    res.json({
      token,
      user: {
        id: user.id,
        email: user.email,
        displayName: user.displayName,
        role: user.role,
      },
    });
  } catch (err) {
    next(err);
  }
});

authRouter.post('/logout', (_req, res) => {
  res.json({ ok: true });
});

authRouter.get('/me', requireAuth, (req: AuthRequest, res) => {
  res.json({ user: req.user });
});
