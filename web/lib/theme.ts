/* 自动主题 TypeScript 封装。真正的算法与偏好存储都在 public/theme-boot.js，
   它由 layout 在 <head> 同步加载，保证首帧无闪烁；此处只提供类型安全调用。 */

export type ThemeMode = "auto" | "light" | "dark";
export type ThemeId = "" | "light";

export interface Geo {
  lat: number;
  lon: number;
  label: string;
}

export interface SunTimes {
  sunrise: Date;
  sunset: Date;
  polar: boolean;
}

export interface StudySyncThemeApi {
  DEFAULT_GEO: Geo;
  MODE_LABEL: Record<ThemeMode, string>;
  getMode(): ThemeMode;
  setMode(mode: ThemeMode): void;
  getGeo(): Geo;
  setGeo(lat: number, lon: number, label?: string): void;
  sunTimes(date?: Date): SunTimes;
  resolve(now?: Date): ThemeId;
  apply(): ThemeId;
  nextSwitch(now?: Date): Date;
  tick(): void;
}

declare global {
  interface Window {
    StudySyncTheme?: StudySyncThemeApi;
  }
}

export const THEME_EVENT = "ss-theme-change";

export function themeApi(): StudySyncThemeApi | null {
  if (typeof window === "undefined") return null;
  return window.StudySyncTheme ?? null;
}

export function fmtClock(d: Date): string {
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
