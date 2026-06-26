import type { TabParamList } from './navigation/types';

/**
 * DEV-ONLY harness for the simulator loop: auto-login with a token + pick the start tab,
 * so screens behind auth can be inspected without tapping. Set `autoLoginToken` to null
 * (and ideally delete this file's usage) before shipping — real auth is Phone/Code.
 */
export const DEV: { autoLoginToken: string | null; initialTab: keyof TabParamList } = {
  autoLoginToken:
    'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIzIiwidHlwZSI6ImFjY2VzcyIsImlhdCI6MTc4MjQ3MzY4NSwiZXhwIjoxNzgyNTYwMDg1fQ.Wp65dwpoLA0ZQZxKbhz1RA7zApyzlfyhBk5rgWZ2w0k',
  initialTab: 'Feed',
};
