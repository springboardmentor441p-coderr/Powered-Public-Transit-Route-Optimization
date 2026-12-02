import { spawn } from 'child_process';
import { env } from '../config/env.ts';

export interface PythonResult<T = unknown> {
  data: T;
  stderr: string;
}

export function runPythonPipeline<T = unknown>(args: string[]): Promise<PythonResult<T>> {
  return new Promise((resolve, reject) => {
    const child = spawn(env.pythonBin, [env.pipelineScript, ...args], {
      cwd: env.rootDir,
      shell: false,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
      },
    });

    let stdout = '';
    let stderr = '';

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });

    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });

    child.on('error', (err) => {
      reject(new Error(`Failed to spawn Python analytics engine: ${err.message}`));
    });

    child.on('close', (code) => {
      if (code !== 0) {
        reject(new Error(`Python analytics engine exited with code ${code}: ${stderr.slice(-800)}`));
        return;
      }
      const trimmed = stdout.trim();
      if (!trimmed) {
        reject(new Error('Python analytics engine returned empty output.'));
        return;
      }
      try {
        const lastLine = trimmed.split('\n').pop() || trimmed;
        const parsed = JSON.parse(lastLine) as T;
        resolve({ data: parsed, stderr });
      } catch (parseErr) {
        reject(new Error(`Failed to parse Python JSON output: ${(parseErr as Error).message}. Output: ${trimmed.slice(0, 300)}`));
      }
    });
  });
}
