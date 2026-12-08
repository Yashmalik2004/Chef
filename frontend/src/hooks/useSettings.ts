import { useCallback, useState } from 'react';

export interface Settings {
  speakReplies: 'voice' | 'always' | 'never';
  voice: string;
  autoSendVoice: boolean;
  repairRounds: number | null; // null = server default
  effects: 'full' | 'reduced';
}

const KEY = 'chef.settings.v2';
const DEFAULTS: Settings = { speakReplies: 'voice', voice: 'alloy', autoSendVoice: true, repairRounds: null, effects: 'full' };

function load(): Settings {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') };
  } catch {
    return DEFAULTS;
  }
}

export function useSettings() {
  const [settings, setSettings] = useState<Settings>(load);
  const update = useCallback((patch: Partial<Settings>) => {
    setSettings((prev) => {
      const next = { ...prev, ...patch };
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });
  }, []);
  return { settings, update };
}
