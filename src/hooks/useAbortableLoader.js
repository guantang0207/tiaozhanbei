import { useCallback, useEffect, useRef } from 'react';

export default function useAbortableLoader(loader) {
  const controllerRef = useRef(null);

  const run = useCallback(() => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    return Promise.resolve(loader({ signal: controller.signal })).finally(() => {
      if (controllerRef.current === controller) controllerRef.current = null;
    });
  }, [loader]);

  useEffect(() => () => {
    controllerRef.current?.abort();
    controllerRef.current = null;
  }, []);

  return run;
}
