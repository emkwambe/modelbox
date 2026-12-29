'use client';

/** The error boundary for /drift. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function DriftError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="The drift report" />;
}
