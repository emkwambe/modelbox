/**
 * A link drawn as a button: for going to another page to start something.
 * It stays a link, so it can be opened in a new tab and is announced as one.
 */

import type { ReactNode } from 'react';
import Link from 'next/link';

import type { ButtonVariant } from './Button';

interface LinkButtonProps {
  href: string;
  variant?: ButtonVariant;
  children: ReactNode;
}

export default function LinkButton({ href, variant = 'primary', children }: LinkButtonProps) {
  return (
    <Link href={href} className={`mb-btn mb-btn--${variant}`}>
      {children}
    </Link>
  );
}
