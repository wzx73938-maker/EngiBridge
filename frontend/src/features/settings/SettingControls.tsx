import { Check, ChevronDown } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '@/lib/cn';

export type SettingSectionProps = {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
};

export function SettingSection({ title, description, children, className }: SettingSectionProps) {
  return (
    <section
      className={cn(
        'rounded-eb-lg border border-eb-line-1 bg-eb-bg-1 p-5 flex flex-col gap-1',
        className,
      )}
    >
      <div className="pb-3 border-b border-eb-line-1">
        <h2 className="text-eb-title font-semibold text-eb-text-1">{title}</h2>
        {description ? (
          <p className="mt-1 text-eb-caption text-eb-text-2">{description}</p>
        ) : null}
      </div>
      <div className="divide-y divide-eb-line-1">{children}</div>
    </section>
  );
}

export type SettingRowProps = {
  title: string;
  description?: string;
  control: ReactNode;
  vertical?: boolean;
};

export function SettingRow({ title, description, control, vertical = false }: SettingRowProps) {
  return (
    <div
      className={cn(
        'py-4 first:pt-4 last:pb-1 flex gap-4',
        vertical ? 'flex-col' : 'flex-col sm:flex-row sm:items-center sm:justify-between',
      )}
    >
      <div className="min-w-0 flex-1">
        <div className="text-eb-body font-medium text-eb-text-1">{title}</div>
        {description ? (
          <p className="mt-0.5 text-eb-caption text-eb-text-2">{description}</p>
        ) : null}
      </div>
      <div className="shrink-0">{control}</div>
    </div>
  );
}

export type SettingSwitchProps = {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  'aria-label': string;
  disabled?: boolean;
};

export function SettingSwitch({
  checked,
  onCheckedChange,
  'aria-label': ariaLabel,
  disabled = false,
}: SettingSwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={() => onCheckedChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 items-center rounded-eb-full border transition-colors duration-120 ease-eb-out cursor-pointer',
        'disabled:opacity-45 disabled:cursor-not-allowed',
        checked
          ? 'bg-eb-accent border-eb-accent'
          : 'bg-eb-bg-2 border-eb-line-2 hover:border-eb-line-3',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'inline-block h-4 w-4 rounded-eb-full transition-transform duration-120 ease-eb-out',
          checked
            ? 'translate-x-5.5 bg-eb-on-accent'
            : 'translate-x-1 bg-eb-text-2',
        )}
      />
    </button>
  );
}

export type SelectOption = {
  value: string;
  label: string;
  subtitle?: string;
};

export type StyledSelectProps = {
  value: string | null;
  options: readonly SelectOption[];
  placeholder: string;
  onValueChange: (value: string) => void;
  'aria-label': string;
  disabled?: boolean;
};

export function StyledSelect({
  value,
  options,
  placeholder,
  onValueChange,
  'aria-label': ariaLabel,
  disabled = false,
}: StyledSelectProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    };
    window.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleKey);
    return () => {
      window.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  const selected = options.find((opt) => opt.value === value);

  return (
    <div ref={containerRef} className="relative min-w-56">
      <button
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'w-full h-8 px-3 rounded-eb-sm bg-eb-bg-2 border border-eb-line-2',
          'hover:border-eb-line-3 text-eb-ui text-eb-text-1',
          'inline-flex items-center justify-between gap-2 cursor-pointer transition-colors duration-120',
          'disabled:opacity-45 disabled:cursor-not-allowed',
        )}
      >
        <span className={cn('truncate', !selected && 'text-eb-text-3')}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown
          size={14}
          strokeWidth={1.5}
          className={cn(
            'text-eb-text-3 shrink-0 transition-transform duration-120',
            open && 'rotate-180',
          )}
          aria-hidden="true"
        />
      </button>

      {open ? (
        <ul
          role="listbox"
          aria-label={ariaLabel}
          className="absolute right-0 mt-1.5 z-40 w-72 max-h-60 overflow-auto rounded-eb-md bg-eb-bg-1 border border-eb-line-2 shadow-eb-2 p-1 flex flex-col gap-0.5"
        >
          {options.map((opt) => {
            const active = opt.value === value;
            return (
              <li key={opt.value} role="option" aria-selected={active}>
                <button
                  type="button"
                  onClick={() => {
                    onValueChange(opt.value);
                    setOpen(false);
                  }}
                  className={cn(
                    'w-full text-left px-2.5 py-2 rounded-eb-sm flex items-start justify-between gap-2 cursor-pointer transition-colors duration-120',
                    active
                      ? 'bg-eb-accent-soft text-eb-text-1'
                      : 'text-eb-text-2 hover:bg-eb-bg-2 hover:text-eb-text-1',
                  )}
                >
                  <div className="min-w-0">
                    <div className="text-eb-ui font-medium truncate">{opt.label}</div>
                    {opt.subtitle ? (
                      <div className="text-eb-caption text-eb-text-3 truncate">{opt.subtitle}</div>
                    ) : null}
                  </div>
                  {active ? (
                    <Check
                      size={14}
                      strokeWidth={2}
                      className="text-eb-accent shrink-0 mt-0.5"
                      aria-hidden="true"
                    />
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
