'use client';

/** The error boundary for /mappings/<id>. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function MappingError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="This mapping" />;
}
