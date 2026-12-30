import { useId } from 'react';

// Orthographic view of a six-hole flange, with the right side shown as a mesh.
export function FlangeDrawing() {
  const id = useId();
  const flange = `${id}-flange`;
  const mesh = `${id}-mesh`;
  const cut = `${id}-cut`;
  const bore = `${id}-bore`;
  return (
    <svg aria-hidden="true" viewBox="0 0 400 300" fill="none"
      className="eb-flange w-full max-w-lg max-h-full text-eb-text-2" stroke="currentColor"
      strokeWidth="1.2" strokeLinejoin="round">
      <defs>
        <pattern id={mesh} width="32" height="24" patternUnits="userSpaceOnUse"
          patternTransform="skewX(-14)">
          <rect width="32" height="24" fill="var(--eb-bg-1)" stroke="none" />
          <path d="M0 0H32L16 12 0 0V24L16 12 32 24H0M0 12H32" stroke="var(--eb-accent)" strokeWidth="0.8" opacity=".6" />
        </pattern>
        <clipPath id={cut}><path d="M200 0H400V300H200Z" /></clipPath>
        <g id={bore}>
          <ellipse rx="13" ry="7" fill="var(--eb-bg-0)" />
          <path d="M-11 3Q0 -4 11 3" opacity=".6" />
        </g>
        <g id={flange}>
          <path d="M60 160V186A140 72 0 0 0 340 186V160" />
          <path d="M60 182A140 72 0 0 0 340 182" opacity=".5" />
          <ellipse cx="200" cy="160" rx="140" ry="72" />
          <ellipse cx="200" cy="160" rx="136" ry="69" opacity=".5" />
          <ellipse cx="200" cy="160" rx="108" ry="55" strokeDasharray="7 4 1 4" opacity=".6" />
          {Array.from({ length: 6 }, (_, i) => {
            const angle = i * Math.PI / 3;
            return <use key={i} href={`#${bore}`} x={200 + 108 * Math.cos(angle)}
              y={160 + 55 * Math.sin(angle)} />;
          })}
          <path d="M121 138V156A79 41 0 0 0 279 156V138" />
          <ellipse cx="200" cy="138" rx="79" ry="41" />
          <path d="M136 85V137A64 33 0 0 0 264 137V85" />
          <ellipse cx="200" cy="85" rx="64" ry="33" />
          <ellipse cx="200" cy="85" rx="60" ry="30" opacity=".55" />
          <ellipse cx="200" cy="85" rx="43" ry="22" fill="var(--eb-bg-0)" />
          <path d="M161 94Q200 65 239 94" opacity=".6" />
        </g>
      </defs>
      <g stroke="var(--eb-line-3)" strokeWidth="1">
        <path d="M23 70L377 250M23 250L377 70M200 20V284" strokeDasharray="12 4 2 4" />
        <path d="M60 167V280M340 167V280M47 273H353M55 278L65 268M335 278L345 268" />
        <path d="M159 79V32M241 79V32M147 40H253M154 45L164 35M236 45L246 35" />
        <path d="M30 88H70M50 68V108M332 50H356M344 38V62" />
      </g>
      <use href={`#${flange}`} fill="var(--eb-bg-1)" />
      <g clipPath={`url(#${cut})`} color="var(--eb-accent)">
        <use href={`#${flange}`} fill={`url(#${mesh})`} />
      </g>
      <path d="M200 28V275" strokeDasharray="12 3 2 3" stroke="var(--eb-text-2)" opacity=".7" />
    </svg>
  );
}
