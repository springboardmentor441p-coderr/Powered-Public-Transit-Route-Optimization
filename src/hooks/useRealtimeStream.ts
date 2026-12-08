import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';

export type StreamConnectionState =
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'polling_fallback';

export function useRealtimeStream(enabled = true) {
  const queryClient = useQueryClient();
  const [connectionState, setConnectionState] = useState<StreamConnectionState>('connecting');
  const [lastEventAt, setLastEventAt] = useState<string | null>(null);
  const errorCountRef = useRef(0);

  useEffect(() => {
    if (!enabled || typeof window === 'undefined' || typeof EventSource === 'undefined') {
      setConnectionState('polling_fallback');
      return;
    }

    let closed = false;
    let source: EventSource | null = null;
    let pollTimer: number | null = null;

    const invalidateRealtimeQueries = () => {
      void queryClient.invalidateQueries({ queryKey: ['realtime-status'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-vehicles'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-delays'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-alerts'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-health'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-unified'] });
    };

    const startPollingFallback = () => {
      if (pollTimer !== null) return;
      setConnectionState('polling_fallback');
      pollTimer = window.setInterval(() => {
        invalidateRealtimeQueries();
      }, 15_000);
    };

    try {
      source = new EventSource('/api/realtime/stream');
      source.onopen = () => {
        if (closed) return;
        errorCountRef.current = 0;
        setConnectionState('connected');
      };
      source.addEventListener('snapshot', (evt) => {
        if (closed) return;
        errorCountRef.current = 0;
        setConnectionState('connected');
        try {
          const parsed = JSON.parse((evt as MessageEvent).data);
          if (parsed?.updatedAt) {
            setLastEventAt(parsed.updatedAt);
          } else {
            setLastEventAt(new Date().toISOString());
          }
          queryClient.setQueryData(['realtime-status'], parsed);
        } catch {
          setLastEventAt(new Date().toISOString());
        }
        void queryClient.invalidateQueries({ queryKey: ['realtime-vehicles'] });
        void queryClient.invalidateQueries({ queryKey: ['realtime-delays'] });
        void queryClient.invalidateQueries({ queryKey: ['realtime-alerts'] });
        void queryClient.invalidateQueries({ queryKey: ['realtime-health'] });
      });
      source.onerror = () => {
        if (closed) return;
        errorCountRef.current += 1;
        if (errorCountRef.current >= 3) {
          source?.close();
          source = null;
          startPollingFallback();
        } else {
          setConnectionState('reconnecting');
        }
      };
    } catch {
      startPollingFallback();
    }

    return () => {
      closed = true;
      source?.close();
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
    };
  }, [enabled, queryClient]);

  return { connectionState, lastEventAt };
}
