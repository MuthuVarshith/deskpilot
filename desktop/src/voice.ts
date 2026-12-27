// The voices that Windows itself has. Only those that work on this computer are taken: some others
// send the text to their maker.
type Speak = (text: string, done: () => void) => () => void;

/** The way to speak this language, or null if Windows has no voice for it. */
export function voiceFor(lang: string): Speak | null {
  const all = typeof speechSynthesis === "undefined" ? [] : speechSynthesis.getVoices();
  const voice = all.find((v) => v.localService && v.lang.toLowerCase().split(/[-_]/)[0] === lang);
  if (!voice) return null;
  return (text, done) => {
    const u = new SpeechSynthesisUtterance(text);
    u.voice = voice;
    u.lang = voice.lang;
    u.onend = u.onerror = done;
    speechSynthesis.speak(u);
    return () => { u.onend = u.onerror = null; speechSynthesis.cancel(); };
  };
}

export function pause(on: boolean): void {
  if (typeof speechSynthesis === "undefined") return;
  if (on) speechSynthesis.pause(); else speechSynthesis.resume();
}
