import { Check, ChevronDown, Lock } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { TargetOption } from '@/api/types';
import { FidelityBadge, ScrollArea, Tooltip } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/cn';
import { CATEGORY_COLOR_VAR, tText } from './locale';

export type TargetFormatPickerProps = {
  targets: readonly TargetOption[];
  selectedFormatId: string | null;
  disabled?: boolean;
  onSelect: (option: TargetOption) => void;
  ariaLabel?: string;
};

export function TargetFormatPicker({
  targets,
  selectedFormatId,
  disabled = false,
  onSelect,
  ariaLabel,
}: TargetFormatPickerProps) {
  const { lang, t } = useI18n();
  const [open, setOpen] = useState(false);
  const [openUpward, setOpenUpward] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const listboxId = useId();

  const selected = targets.find((opt) => opt.format.id === selectedFormatId) ?? null;
  const availableTargets = targets.filter((opt) => opt.available);
  const unavailableTargets = targets.filter((opt) => !opt.available);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handlePointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    window.addEventListener('mousedown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('mousedown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const handleToggle = () => {
    if (disabled || targets.length === 0) {
      return;
    }
    if (!open && triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom;
      setOpenUpward(spaceBelow < 260 && rect.top > 240);
    }
    setOpen((prev) => !prev);
  };

  const placeholder = tText(t, lang, 'workspace.selectTarget', '选择格式', 'Select format');

  return (
    <div ref={containerRef} className="relative shrink-0">
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled || targets.length === 0}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-label={ariaLabel ?? tText(t, lang, 'workspace.targetFormat', '目标格式', 'Target format')}
        onClick={handleToggle}
        className={cn(
          'inline-flex items-center justify-between gap-2 h-8 min-w-28 px-2.5 rounded-eb-sm border',
          'bg-eb-bg-2 text-eb-ui transition-colors duration-120 ease-eb-out select-none cursor-pointer',
          'disabled:opacity-45 disabled:cursor-not-allowed',
          open
            ? 'border-eb-accent-line bg-eb-bg-3 text-eb-text-1'
            : 'border-eb-line-2 hover:border-eb-line-3 hover:bg-eb-bg-3 text-eb-text-1',
        )}
      >
        <span className="inline-flex items-center gap-1.5 min-w-0">
          {selected ? (
            <>
              <span
                aria-hidden="true"
                style={{ backgroundColor: CATEGORY_COLOR_VAR[selected.format.category] }}
                className="h-1.5 w-1.5 rounded-eb-full shrink-0"
              />
              <span className="eb-ext-label text-eb-caption font-semibold text-eb-text-1 truncate">
                {selected.format.id}
              </span>
            </>
          ) : (
            <span className="text-eb-caption text-eb-text-3 truncate">{placeholder}</span>
          )}
        </span>
        <ChevronDown
          size={14}
          strokeWidth={1.5}
          aria-hidden="true"
          className={cn(
            'text-eb-text-3 shrink-0 transition-transform duration-120',
            open && 'rotate-180 text-eb-text-1',
          )}
        />
      </button>

      {open ? (
        <div
          id={listboxId}
          role="listbox"
          aria-label={tText(t, lang, 'workspace.targetList', '可选目标格式', 'Available targets')}
          className={cn(
            'absolute right-0 z-50 w-72 rounded-eb-md border border-eb-line-2 bg-eb-bg-2 shadow-eb-2 overflow-hidden',
            openUpward ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
          )}
        >
          <ScrollArea className="max-h-64">
            <div className="p-1.5 flex flex-col gap-0.5">
              {availableTargets.length === 0 ? (
                <div className="px-2.5 py-3 text-center text-eb-caption text-eb-text-3">
                  {tText(t, lang, 'workspace.noAvailableTargets', '暂无可用目标格式', 'No available target formats')}
                </div>
              ) : (
                availableTargets.map((option) => {
                  const isSelected = option.format.id === selectedFormatId;
                  return (
                    <button
                      key={option.format.id}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      onClick={() => {
                        onSelect(option);
                        setOpen(false);
                      }}
                      className={cn(
                        'w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-eb-sm text-left',
                        'transition-colors duration-120 ease-eb-out cursor-pointer',
                        isSelected
                          ? 'bg-eb-accent-soft text-eb-text-1'
                          : 'hover:bg-eb-bg-3 text-eb-text-1',
                      )}
                    >
                      <div className="min-w-0 flex items-center gap-2">
                        <span
                          aria-hidden="true"
                          style={{ backgroundColor: CATEGORY_COLOR_VAR[option.format.category] }}
                          className="h-1.5 w-1.5 rounded-eb-full shrink-0"
                        />
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="eb-ext-label text-eb-caption font-semibold text-eb-text-1">
                              {option.format.id}
                            </span>
                            <span className="text-eb-caption text-eb-text-2 truncate">
                              {option.format.label}
                            </span>
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <FidelityBadge fidelity={option.route.fidelity} />
                        {isSelected ? (
                          <Check size={14} strokeWidth={1.75} className="text-eb-accent shrink-0" aria-hidden="true" />
                        ) : null}
                      </div>
                    </button>
                  );
                })
              )}

              {unavailableTargets.length > 0 ? (
                <>
                  <div className="my-1 border-t border-eb-line-1" />
                  <div className="px-2.5 py-1 text-eb-caption text-eb-text-3">
                    {tText(t, lang, 'workspace.missingEngineTargets', '缺少本机引擎', 'Missing local engine')}
                  </div>
                  {unavailableTargets.map((option) => {
                    const hint =
                      option.install_hints[0]?.title ??
                      option.missing_engines.join(', ') ??
                      tText(t, lang, 'workspace.engineMissing', '未检测到所需引擎', 'Required engine missing');
                    return (
                      <Tooltip key={option.format.id} content={hint} side="left">
                        <div
                          aria-disabled="true"
                          className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-eb-sm opacity-45 cursor-not-allowed select-none"
                        >
                          <div className="min-w-0 flex items-center gap-2">
                            <Lock size={12} strokeWidth={1.5} className="text-eb-text-3 shrink-0" aria-hidden="true" />
                            <span className="eb-ext-label text-eb-caption text-eb-text-2">
                              {option.format.id}
                            </span>
                            <span className="text-eb-caption text-eb-text-3 truncate">
                              {option.format.label}
                            </span>
                          </div>
                        </div>
                      </Tooltip>
                    );
                  })}
                </>
              ) : null}
            </div>
          </ScrollArea>
        </div>
      ) : null}
    </div>
  );
}
