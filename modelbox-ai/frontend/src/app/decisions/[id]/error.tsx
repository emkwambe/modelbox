'use client';

/** The error boundary for /decisions/<id>. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function DecisionError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="This decision" />;
}
