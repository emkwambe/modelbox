'use client';

/** The error boundary for /decisions/new. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function OpenDecisionError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="Opening a decision" />;
}
