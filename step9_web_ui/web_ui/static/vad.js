// Decides when to stop recording, from the microphone loudness (RMS, 0..1). No DOM code.

export class SilenceDetector {
  /**
   * speechThreshold: loudness that counts as speech
   * silenceMs:  stop this long after the last speech
   * noSpeechMs: give up if nothing was said for this long
   * maxMs:      hard limit for one recording
   */
  constructor({ speechThreshold = 0.02, silenceMs = 1400, noSpeechMs = 6000, maxMs = 30000 } = {}) {
    Object.assign(this, { speechThreshold, silenceMs, noSpeechMs, maxMs });
    this.startedAt = 0;
    this.lastSpeechAt = 0;
    this.heardSpeech = false;
  }

  start(nowMs) {
    this.startedAt = nowMs;
    this.lastSpeechAt = nowMs;
    this.heardSpeech = false;
  }

  /** Returns 'continue', 'stop_silence', 'stop_no_speech' or 'stop_max'. */
  feed(rms, nowMs) {
    if (rms >= this.speechThreshold) {
      this.heardSpeech = true;
      this.lastSpeechAt = nowMs;
    }
    if (nowMs - this.startedAt >= this.maxMs) return 'stop_max';
    if (this.heardSpeech && nowMs - this.lastSpeechAt >= this.silenceMs) return 'stop_silence';
    if (!this.heardSpeech && nowMs - this.startedAt >= this.noSpeechMs) return 'stop_no_speech';
    return 'continue';
  }
}