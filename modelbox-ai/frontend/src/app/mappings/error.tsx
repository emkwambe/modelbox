'use client';

/** The error boundary for /mappings. Wording only; the behaviour is `RouteError`. */

import RouteError from '@/components/ui/RouteError';
import type { RouteErrorProps } from '@/components/ui/RouteError';

export default function MappingsError(props: Omit<RouteErrorProps, 'surface'>) {
  return <RouteError {...props} surface="The mapping list" />;
}
