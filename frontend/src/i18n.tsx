import { createContext, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import type { Language } from './types';
import entries from './translations.json';

type LocaleEntry = { RU?: string; KZ: string; EN: string };
const dictionary: Record<string, LocaleEntry> = entries;
const locales: Record<Language, string> = {RU:'ru-RU',KZ:'kk-KZ',EN:'en-US'};
const valid = (value: unknown): value is Language => value === 'RU' || value === 'KZ' || value === 'EN';
const storageKey = 'observation_interface_language';
const stored = () => { try { return localStorage.getItem(storageKey); } catch { return null; } };
let currentLanguage: Language = valid(stored()) ? stored() as Language : 'RU';

export const getLanguage = () => currentLanguage;
export const localeTag = () => locales[currentLanguage];
export const hasStoredLanguage = () => valid(stored());

export function tr(source: string, args: unknown[] = []): string {
  const key = source.trim();
  const signatureError = 'ЭЦП не прошла проверку:';
  if (key.startsWith(signatureError + ' ')) {
    return tr(signatureError) + ' ' + key.slice(signatureError.length).trim().split(', ').map(part => tr(part)).join(', ');
  }
  const translated = dictionary[key]?.[currentLanguage] ?? key;
  const value = translated.replace(/\{(\d+)\}/g,(match,index) => index in args ? String(args[Number(index)]) : match);
  return source.slice(0,source.indexOf(key)) + value + source.slice(source.indexOf(key)+key.length);
}

const LocaleContext = createContext<{language:Language;setLanguage:(language:Language)=>void}>({language:currentLanguage,setLanguage:()=>{}});

export function LocaleProvider({children}:{children:ReactNode}) {
  const [language,setState] = useState<Language>(currentLanguage);
  currentLanguage = language;
  const setLanguage = (next:Language) => {
    currentLanguage=next;
    try { localStorage.setItem(storageKey,next); } catch {}
    document.cookie='observation_ui_language='+next+'; Path=/; SameSite=Lax; Max-Age=31536000';
    setState(next);
  };
  useEffect(()=>{ document.documentElement.lang=language==='KZ'?'kk':language.toLowerCase(); document.cookie='observation_ui_language='+language+'; Path=/; SameSite=Lax; Max-Age=31536000'; document.title=tr('Система учёта взаимопосещений'); },[language]);
  return <LocaleContext.Provider value={{language,setLanguage}}>{children}</LocaleContext.Provider>;
}
export const useLocale = () => useContext(LocaleContext);

export function LocalePicker() {
  const {language,setLanguage}=useLocale();
  return <div className="ui-language-switch" role="group" aria-label={tr('Язык интерфейса')}>
    {(['RU','KZ','EN'] as Language[]).map(code => <button type="button" key={code} title={code==='RU'?'Русский':code==='KZ'?'Қазақша':'English'}
      className={language===code?'active':''} aria-pressed={language===code} onClick={()=>setLanguage(code)}>{code}</button>)}
  </div>;
}
