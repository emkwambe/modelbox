'use client';

/** The error boundary for /synthesize. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function SynthesizeError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="The page for drafting a model" />;
}
