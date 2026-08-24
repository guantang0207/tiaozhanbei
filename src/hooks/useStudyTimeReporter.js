import { useCallback, useEffect, useRef, useState } from 'react';
import { reportStudyTime } from '../shared/api/client';

const OUTBOX_KEY = 'zhixue:study-time-outbox:v1';
let flushPromise = null;

function readOutbox() {
  try {
    const value = JSON.parse(localStorage.getItem(OUTBOX_KEY));
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

function writeOutbox(items) {
  try {
    if (items.length) localStorage.setItem(OUTBOX_KEY, JSON.stringify(items));
    else localStorage.removeItem(OUTBOX_KEY);
  } catch {
    // Storage can be unavailable; keepalive delivery is still attempted below.
  }
}

function createAttemptId() {
  return globalThis.crypto?.randomUUID?.() || `study-${Date.now()}-${Math.random()}`;
}

function enqueue(courseId, seconds) {
  const item = { courseId, seconds, clientAttemptId: createAttemptId() };
  const items = [...readOutbox(), item].slice(-100);
  writeOutbox(items);
  return item;
}

export function flushStudyTimeOutbox() {
  if (flushPromise) return flushPromise;
  flushPromise = (async () => {
    const pending = readOutbox();
    const failed = [];
    for (const item of pending) {
      try {
        await reportStudyTime(item.courseId, item.seconds, item.clientAttemptId);
      } catch {
        failed.push(item);
      }
    }
    const attemptedIds = new Set(pending.map(item => item.clientAttemptId));
    const queuedDuringFlush = readOutbox().filter(
      item => !attemptedIds.has(item.clientAttemptId),
    );
    writeOutbox([...failed, ...queuedDuringFlush]);
    return { sent: pending.length - failed.length, pending: failed.length };
  })().finally(() => {
    flushPromise = null;
  });
  return flushPromise;
}

export function clearLocalLearningCache() {
  localStorage.removeItem('zhixue:last-course:v1');
  sessionStorage.removeItem('zhixue:new-course-workflow:v1');
}

export default function useStudyTimeReporter(courseId) {
  const [pendingCount, setPendingCount] = useState(() => readOutbox().length);
  const mountedRef = useRef(true);
  const activeStartedRef = useRef(document.visibilityState === 'visible' ? Date.now() : null);
  const accumulatedMsRef = useRef(0);

  const flush = useCallback(() => flushStudyTimeOutbox().then(result => {
    if (mountedRef.current) setPendingCount(result.pending);
    return result;
  }), []);

  const pause = useCallback(() => {
    if (activeStartedRef.current !== null) {
      accumulatedMsRef.current += Date.now() - activeStartedRef.current;
      activeStartedRef.current = null;
    }
  }, []);

  const resume = useCallback(() => {
    if (activeStartedRef.current === null && document.visibilityState === 'visible') {
      activeStartedRef.current = Date.now();
    }
  }, []);

  const reportSegment = useCallback(() => {
    pause();
    const seconds = Math.floor(accumulatedMsRef.current / 1000);
    if (seconds >= 5 && courseId) {
      accumulatedMsRef.current -= seconds * 1000;
      enqueue(courseId, seconds);
      if (mountedRef.current) setPendingCount(readOutbox().length);
      void flush();
    }
    resume();
  }, [courseId, flush, pause, resume]);

  useEffect(() => {
    mountedRef.current = true;
    void flush();
    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        reportSegment();
        pause();
      } else {
        resume();
        void flush();
      }
    };
    const onPageHide = () => reportSegment();
    const interval = window.setInterval(reportSegment, 30_000);
    document.addEventListener('visibilitychange', onVisibilityChange);
    window.addEventListener('pagehide', onPageHide);
    return () => {
      mountedRef.current = false;
      window.clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibilityChange);
      window.removeEventListener('pagehide', onPageHide);
      reportSegment();
    };
  }, [flush, pause, reportSegment, resume]);

  return pendingCount;
}
