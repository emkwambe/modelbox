/** Layout shared by the decision pages. One column, so it holds at 375 px. */

import { color, radius, space, type } from '@/styles/tokens';

/** The top padding clears the fixed account badge, which spans a narrow page. */
export const page: React.CSSProperties = {
  maxWidth: 820,
  margin: '0 auto',
  padding: `56px ${space.lg}px ${space.xxl}px`,
  display: 'flex',
  flexDirection: 'column',
  gap: space.lg,
};

export const heading: React.CSSProperties = { fontSize: type.h2.size, fontWeight: type.h2.weight, margin: 0 };

export const subheading: React.CSSProperties = { fontSize: type.h3.size, fontWeight: type.h3.weight, margin: 0 };

export const actHeading: React.CSSProperties = { fontSize: type.uiSmall.size, fontWeight: type.h3.weight, margin: 0 };

export const lede:React.CSSProperties = { color: color.neutral[600], margin: 0 };

export const meta: React.CSSProperties = {
  color: color.neutral[600],
  fontSize: type.uiSmall.size,
  lineHeight: type.uiSmall.lineHeight,
  margin: 0,
};

export const link: React.CSSProperties = { color: color.blue };

export const row: React.CSSProperties = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: space.sm };

export const stack: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: space.sm };

export const plainList: React.CSSProperties = { ...stack, listStyle: 'none', padding: 0, margin: 0 };

export const card: React.CSSProperties = {
  ...stack,
  padding: space.md,
  border: `1px solid ${color.neutral[200]}`,
  borderRadius: radius.lg,
  background: color.white,
};
