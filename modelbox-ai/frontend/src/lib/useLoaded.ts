/**
 * One request's state, for a page made of several that fail separately.
 *
 * "Not read yet" and "could not be read" are states of their own, so neither
 * can be shown as an empty list.
 */

import { useCallback, useEffect, useState } from 'react';

import { errMessage, errorKind } from './errors';
import type { ErrorKind } from './errors';

export type Loaded<T> =
  | { state: 'loading' }
  | { state: 'failed'; message: string; kind: ErrorKind }
  | { state: 'ready'; value: T };

const LOADING = { state: 'loading' } as const;

/** The value once there is one. */
export function ready<T>(loaded: Loaded<T>): T | null {
  return loaded.state === 'ready' ? loaded.value : null;
}

/**
 * Runs `load` when it changes, and again on `reload`. Give it a `useCallback`,
 * or null while there is nothing to ask for. An answer to an earlier `load` is
 * dropped: after a change of workspace, the last workspace's records must not
 * arrive late and stay.
 */
export function useLoaded<T>(load: (() => Promise<T>) | null): [Loaded<T>, () => void] {
  const [loaded, setLoaded] = useState<Loaded<T>>(LOADING);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    setLoaded(LOADING);
    if (!load) return undefined;
    let live = true;
    load()
      .then((value) => live && setLoaded({ state: 'ready', value }))
      .catch((e) => live && setLoaded({ state: 'failed', message: errMessage(e), kind: errorKind(e) }));
    return () => {
      live = false;
    };
  }, [load, asked]);
  return [loaded, useCallback(() => setAsked((n) => n + 1), [])];
}
