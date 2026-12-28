import type { SVGProps } from "react";

/**
 * Super Atoms brand-mark from the Apricot Paper prototype: three rotated orbits around
 * a solid centre dot. Matches public/favicon.svg and inherits currentColor.
 */
export function BrandMark({ className, ...props }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      aria-hidden="true"
      className={className}
      {...props}
    >
      <circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none" />
      <ellipse cx="12" cy="12" rx="9.6" ry="4.1" />
      <ellipse cx="12" cy="12" rx="9.6" ry="4.1" transform="rotate(60 12 12)" />
      <ellipse cx="12" cy="12" rx="9.6" ry="4.1" transform="rotate(120 12 12)" />
    </svg>
  );
}
