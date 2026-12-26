import { useCallback } from 'react';
import type { Language } from '@/api/types';
import { useAppStore } from '@/store/appStore';
import { translate, translations, zhCN, enUS, type TranslationKey } from './translations';

export { translate, translations, zhCN, enUS, type TranslationKey };

export function useI18n(): {
  lang: Language;
  t: (key: string, vars?: Record<string, string | number>) => string;
} {
  const lang = useAppStore((s) => s.settings.language);
  const t = useCallback(
    (key: string, vars?: Record<string, string | number>) => translate(lang, key, vars),
    [lang],
  );
  return { lang, t };
}
