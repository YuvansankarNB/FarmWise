import React, { useState, useRef, useEffect, useCallback } from 'react';
import {
  Mic, MicOff, Send, X, Trash2, Volume2, VolumeX,
  Loader2, Sparkles, MessageSquare, Globe
} from 'lucide-react';
import { api } from '../services/api';

const SUGGESTED_COMMANDS_EN = [
  'Show all paddy cultivation villages',
  'Show agricultural statistics in Coimbatore',
  'What is the rainfall forecast in Thanjavur?',
  'Compare paddy market prices between Madurai and Salem',
  'Display disease-affected parcels',
  'Show disease-affected parcels in Sivagiri',
  'Only show paddy fields',
  'Toggle disease heatmap',
  'Reset all filters'
];

const SUGGESTED_COMMANDS_TA = [
  'நெல் பயிரிடும் கிராமங்களைக் காட்டு',
  'கோயம்புத்தூர் வேளாண் தகவல்',
  'தஞ்சாவூர் மழை வானிலை',
  'தென்காசியில் நோய் பாதித்த நிலங்களைக் காட்டு',
  'தூத்துக்குடியில் நிலக்கடலை நிலங்களைக் காட்டு',
  'தென்னை நிலங்களைக் காட்டு',
  'அதிக ஆபத்துள்ள பகுதிகளைக் காட்டு',
  'சரிபார்க்கப்படாத புகைப்படங்களைக் காட்டு',
  'வடிகட்டிகளை மீட்டமை'
];

const getWelcomeMessage = (lang) => ({
  role: 'assistant',
  text: lang === 'ta'
    ? 'வணக்கம் அதிகாரி! மைக் பொத்தானை அழுத்தி தமிழில் பேசலாம் அல்லது கீழே உள்ள கட்டளைகளைத் தட்டச்சு செய்யலாம்.'
    : 'Hello Officer. Click the mic to speak or type a command to filter villages, crops, disease-affected parcels, or zoom the GIS map.',
  timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
});

export default function AdminVoiceChatbot({
  selectedFilters = {},
  onApplyGisCommand = () => {}
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [lang, setLang] = useState('en');
  const [messages, setMessages] = useState([getWelcomeMessage('en')]);
  const [inputText, setInputText] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [speakingIdx, setSpeakingIdx] = useState(null);
  const [availableVoices, setAvailableVoices] = useState([]);
  const [voiceStatus, setVoiceStatus] = useState('');

  const mediaRecorderRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recognitionRef = useRef(null);
  const scrollRef = useRef(null);
  const executeCommandRef = useRef(null);
  const utteranceRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    const loadVoices = () => {
      const v = window.speechSynthesis.getVoices();
      if (v && v.length > 0) setAvailableVoices(v);
    };
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
    return () => {
      window.speechSynthesis.onvoiceschanged = null;
    };
  }, []);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, isProcessing]);

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        try { recognitionRef.current.stop(); } catch (_) {}
      }
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  const stopSpeaking = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setSpeakingIdx(null);
  }, []);

  const sanitizeForSpeech = (rawText, isTa) => {
    if (!rawText) return '';
    let cleaned = rawText
      .replace(/https?:\/\/\S+/g, '')
      .replace(/[•\[\]#*`_]/g, ' ')
      .replace(/°C/g, isTa ? ' டிகிரி செல்சியஸ் ' : ' degrees Celsius ')
      .replace(/%/g, isTa ? ' சதவீதம் ' : ' percent ')
      .replace(/\bmm\b/gi, isTa ? ' மில்லிமீட்டர் ' : ' millimeters ')
      .replace(/₹\s*(\d+)/g, isTa ? '$1 ரூபாய் ' : '$1 rupees ');
    if (isTa) {
      // Remove stray English words so ta-IN speech synthesizer speaks pure Tamil smoothly
      cleaned = cleaned.replace(/[A-Za-z]+/g, ' ');
    }
    return cleaned.replace(/\s+/g, ' ').trim();
  };

  const speakText = useCallback((text, msgIdx = null, force = false) => {
    if ((!ttsEnabled && !force) || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    if (!text) return;
    try {
      const synth = window.speechSynthesis;
      const wasBusy = synth.speaking || synth.pending;
      if (wasBusy) {
        synth.cancel();
      }

      const hasTamil = /[\u0B80-\u0BFF]/.test(text);
      const cleanSpeech = sanitizeForSpeech(text, hasTamil);
      if (!cleanSpeech) return;

      const doSpeak = () => {
        const utterance = new SpeechSynthesisUtterance(cleanSpeech);
        utterance.lang = hasTamil ? 'ta-IN' : 'en-IN';
        utterance.rate = hasTamil ? 0.92 : 0.98;
        utterance.pitch = 1.0;
        utterance.volume = 1.0;

        const voices = availableVoices.length > 0 ? availableVoices : synth.getVoices();
        if (voices && voices.length > 0) {
          const matchVoice = hasTamil
            ? (voices.find((v) => v.lang.toLowerCase() === 'ta-in' || v.lang.toLowerCase().startsWith('ta')) ||
               voices.find((v) => v.name.toLowerCase().includes('tamil')))
            : (voices.find((v) => v.lang.toLowerCase() === 'en-in') ||
               voices.find((v) => v.lang.toLowerCase().startsWith('en')));
          if (matchVoice) {
            utterance.voice = matchVoice;
          } else if (hasTamil) {
            setVoiceStatus('Note: No Tamil (ta-IN) TTS voice installed on this system; browser default voice used.');
          }
        }

        utterance.onstart = () => setSpeakingIdx(msgIdx);
        utterance.onend = () => {
          utteranceRef.current = null;
          setSpeakingIdx(null);
        };
        utterance.onerror = (ev) => {
          console.warn('[AdminVoice] SpeechSynthesis error:', ev?.error);
          utteranceRef.current = null;
          setSpeakingIdx(null);
        };

        // Keep strong ref to prevent Chrome GC bug
        utteranceRef.current = utterance;
        synth.speak(utterance);
        if (synth.paused) {
          synth.resume();
        }
      };

      if (wasBusy) {
        setTimeout(doSpeak, 60);
      } else {
        doSpeak();
      }
    } catch (e) {
      console.warn('SpeechSynthesis unavailable:', e);
      setSpeakingIdx(null);
    }
  }, [ttsEnabled, availableVoices]);

  const executeCommand = useCallback(async (commandText) => {
    const trimmed = (commandText || '').trim();
    if (!trimmed || isProcessing) return;

    const now = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const userMsg = { role: 'user', text: trimmed, timestamp: now };
    setMessages((prev) => [...prev, userMsg]);
    setInputText('');
    setIsProcessing(true);
    setVoiceStatus('');

    try {
      const historyPayload = messages.slice(-6).map((m) => ({ role: m.role, content: m.text }));
      const res = await api.adminGisChat(trimmed, selectedFilters, historyPayload, lang);

      onApplyGisCommand({
        filters: res.applied_filters,
        heatmapEnabled: res.heatmap_enabled,
        mapCenter: res.map_center,
        action: res.action
      });

      const replyText = res.reply || (lang === 'ta' ? 'GIS வடிகட்டிகள் புதுப்பிக்கப்பட்டன.' : 'GIS filters updated.');
      const nextIdx = messages.length + 1;
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: replyText,
          meta: res.parser === 'groq-llm' ? 'Groq LLM' : 'GIS NLU',
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);
      speakText(replyText, nextIdx);
    } catch (err) {
      console.error('GIS chat error:', err);
      const errText = lang === 'ta'
        ? 'இந்தக் கட்டளையை இப்போது செயல்படுத்த முடியவில்லை. மீண்டும் முயற்சிக்கவும்.'
        : 'Unable to process that GIS command right now. Please try again or use the filter bar.';
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: errText,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);
    } finally {
      setIsProcessing(false);
    }
  }, [isProcessing, messages, selectedFilters, lang, onApplyGisCommand, speakText]);

  useEffect(() => {
    executeCommandRef.current = executeCommand;
  }, [executeCommand]);

  const stopRecording = useCallback(() => {
    if (recognitionRef.current) {
      try { recognitionRef.current.stop(); } catch (_) {}
      recognitionRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try { mediaRecorderRef.current.stop(); } catch (_) {}
    }
    setIsRecording(false);
  }, []);

  // Strategy matching farmer-side ChatbotDrawer:
  // Primary: Browser SpeechRecognition (ta-IN / en-IN, live interim results)
  // Fallback: MediaRecorder -> /api/voice/transcribe (Groq Whisper)
  const handleToggleRecording = async () => {
    setVoiceStatus('');
    if (isRecording) {
      stopRecording();
      return;
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      if (!navigator.mediaDevices?.getUserMedia) {
        setVoiceStatus(
          lang === 'ta'
            ? 'உங்கள் உலாவியில் குரல் உள்ளீடு ஆதரிக்கப்படவில்லை. தட்டச்சு செய்யவும்.'
            : 'Speech recognition is not supported in this browser. Please type your command.'
        );
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        audioChunksRef.current = [];
        const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : 'audio/webm';
        const recorder = new MediaRecorder(stream, { mimeType });
        recorder.ondataavailable = (e) => {
          if (e.data.size > 0) audioChunksRef.current.push(e.data);
        };
        recorder.onstop = async () => {
          stream.getTracks().forEach((t) => t.stop());
          if (audioChunksRef.current.length === 0) {
            setIsRecording(false);
            return;
          }
          const blob = new Blob(audioChunksRef.current, { type: mimeType });
          setIsRecording(false);
          setIsProcessing(true);
          setVoiceStatus(lang === 'ta' ? 'Whisper மூலம் மொழிபெயர்க்கிறது...' : 'Transcribing with Whisper...');
          try {
            const result = await api.transcribeVoice(blob, lang);
            setIsProcessing(false);
            if (result?.text) {
              await executeCommandRef.current(result.text);
            } else {
              setVoiceStatus(result?.message || (lang === 'ta' ? 'குரலைப் புரிந்துகொள்ள முடியவில்லை.' : 'Could not transcribe audio. Please type your command.'));
            }
          } catch (e) {
            setIsProcessing(false);
            setVoiceStatus(lang === 'ta' ? 'குரல் பதிவு தோல்வியடைந்தது.' : 'Whisper transcription failed. Please type your command.');
          }
        };
        recorder.start(250);
        mediaRecorderRef.current = recorder;
        setIsRecording(true);
        setVoiceStatus(lang === 'ta' ? 'பதிவாகிறது... நிறுத்த மீண்டும் மைக்கை அழுத்தவும்.' : 'Recording... Click mic again to stop.');
      } catch (err) {
        setVoiceStatus(
          lang === 'ta'
            ? 'மைக்ரோஃபோன் அனுமதி மறுக்கப்பட்டது.'
            : 'Microphone permission denied. Please allow microphone access in browser settings.'
        );
      }
      return;
    }

    // Primary: Browser SpeechRecognition (works instantly in Chrome/Edge)
    const recog = new SpeechRecognition();
    recog.lang = lang === 'ta' ? 'ta-IN' : 'en-IN';
    recog.continuous = false;
    recog.interimResults = true;
    recog.maxAlternatives = 1;

    let finalTranscript = '';

    recog.onstart = () => {
      setIsRecording(true);
      setVoiceStatus(lang === 'ta' ? 'கேட்கிறது... தமிழில் அல்லது ஆங்கிலத்தில் பேசவும்.' : 'Listening... Speak your GIS command.');
    };

    recog.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) {
          finalTranscript += t + ' ';
        } else {
          interim = t;
        }
      }
      setInputText((finalTranscript + interim).trim());
    };

    recog.onerror = (e) => {
      console.warn('[AdminVoice] SpeechRecognition error:', e.error);
      if (e.error === 'not-allowed' || e.error === 'permission-denied') {
        setVoiceStatus(lang === 'ta' ? 'மைக்ரோஃபோன் அனுமதி மறுக்கப்பட்டது.' : 'Microphone permission denied. Please enable mic access in your browser.');
      } else if (e.error === 'no-speech') {
        setVoiceStatus(lang === 'ta' ? 'குரல் கேட்கவில்லை. மீண்டும் முயற்சிக்கவும்.' : 'No speech detected. Please try again.');
      } else {
        setVoiceStatus(`Speech recognition error: ${e.error}`);
      }
      setIsRecording(false);
      recognitionRef.current = null;
    };

    recog.onend = () => {
      setIsRecording(false);
      recognitionRef.current = null;
      const spoken = finalTranscript.trim();
      if (spoken) {
        setVoiceStatus('');
        executeCommandRef.current(spoken);
      }
    };

    recognitionRef.current = recog;
    try {
      recog.start();
    } catch (err) {
      console.warn('[AdminVoice] start failed:', err);
      setIsRecording(false);
      setVoiceStatus(lang === 'ta' ? 'மைக் தொடங்க முடியவில்லை.' : 'Could not start microphone. Please try typing your command.');
    }
  };

  const handleSelectLanguage = (nextLang) => {
    setLang(nextLang);
    stopSpeaking();
    setMessages((prev) => (prev.length <= 1 ? [getWelcomeMessage(nextLang)] : prev));
  };

  const handleClear = () => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setMessages([
      {
        role: 'assistant',
        text: lang === 'ta'
          ? 'உரையாடல் அழிக்கப்பட்டது. அடுத்த GIS கட்டளையைப் பேசலாம் அல்லது தட்டச்சு செய்யலாம்.'
          : 'Conversation cleared. Ready for your next GIS voice or text command.',
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);
    setVoiceStatus('');
  };

  const suggestedCommands = lang === 'ta' ? SUGGESTED_COMMANDS_TA : SUGGESTED_COMMANDS_EN;

  return (
    <div className="fixed bottom-5 right-5 z-[1200] flex flex-col items-end gap-3">
      {isOpen && (
        <div className="w-[360px] sm:w-[420px] max-h-[560px] bg-white rounded-3xl shadow-2xl border border-slate-200 flex flex-col overflow-hidden">
          {/* Header */}
          <div className="bg-slate-900 text-white px-4 py-3 flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-emerald-600 flex items-center justify-center">
                <Sparkles className="w-4 h-4 text-white" />
              </div>
              <div>
                <h4 className="text-sm font-bold leading-tight">
                  {lang === 'ta' ? 'GIS குரல் AI உதவியாளர்' : 'GIS Voice AI Assistant'}
                </h4>
                <p className="text-[11px] text-slate-300">
                  {lang === 'ta' ? 'தமிழ் / English குரல் & உரை' : 'SpeechRecognition + Whisper & Groq'}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-1">
              <div className="flex items-center bg-slate-800 rounded-lg p-0.5 border border-slate-700">
                <button
                  type="button"
                  onClick={() => handleSelectLanguage('en')}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-bold transition-colors cursor-pointer ${
                    lang === 'en' ? 'bg-emerald-600 text-white' : 'text-slate-300 hover:text-white'
                  }`}
                >
                  English
                </button>
                <button
                  type="button"
                  onClick={() => handleSelectLanguage('ta')}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-bold transition-colors cursor-pointer ${
                    lang === 'ta' ? 'bg-emerald-600 text-white' : 'text-slate-300 hover:text-white'
                  }`}
                >
                  தமிழ்
                </button>
              </div>
              <button
                onClick={() => {
                  if (ttsEnabled) stopSpeaking();
                  setTtsEnabled((v) => !v);
                }}
                title={ttsEnabled ? 'Auto-speak ON (click to mute)' : 'Auto-speak OFF (click to enable)'}
                className={`p-1.5 rounded-lg cursor-pointer ${
                  ttsEnabled ? 'bg-emerald-700/60 text-emerald-200 hover:bg-emerald-700' : 'hover:bg-slate-800 text-slate-400 hover:text-white'
                }`}
              >
                {ttsEnabled ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
              </button>
              <button
                onClick={handleClear}
                title="Clear conversation"
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white cursor-pointer"
              >
                <Trash2 className="w-4 h-4" />
              </button>
              <button
                onClick={() => setIsOpen(false)}
                title="Close assistant"
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Suggested Voice Commands */}
          <div className="px-3 py-2 bg-slate-50 border-b border-slate-200/80 flex items-center gap-1.5 overflow-x-auto">
            {suggestedCommands.map((cmd) => (
              <button
                key={cmd}
                onClick={() => executeCommand(cmd)}
                disabled={isProcessing}
                className="shrink-0 text-[11px] font-medium px-2.5 py-1 rounded-full bg-white border border-slate-200 text-slate-700 hover:border-emerald-500 hover:text-emerald-700 transition-colors cursor-pointer"
              >
                {cmd}
              </button>
            ))}
          </div>

          {/* Conversation History */}
          <div ref={scrollRef} className="flex-1 overflow-y-auto p-3.5 space-y-3 bg-slate-50/40 max-h-[320px]">
            {messages.map((m, idx) => (
              <div key={idx} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
                <div
                  className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed shadow-xs ${
                    m.role === 'user'
                      ? 'bg-emerald-700 text-white rounded-br-sm'
                      : 'bg-white border border-slate-200 text-slate-800 rounded-bl-sm'
                  }`}
                >
                  <p>{m.text}</p>
                  <div className={`mt-1 text-[10px] flex items-center justify-between gap-2 ${m.role === 'user' ? 'text-emerald-100' : 'text-slate-400'}`}>
                    <div className="flex items-center gap-2">
                      <span>{m.timestamp}</span>
                      {m.meta && <span className="font-semibold text-emerald-700">{m.meta}</span>}
                    </div>
                    {m.role === 'assistant' && (
                      <button
                        type="button"
                        onClick={() => (speakingIdx === idx ? stopSpeaking() : speakText(m.text, idx, true))}
                        title={speakingIdx === idx ? 'Stop speaking' : 'Speak aloud'}
                        className="flex items-center gap-1 text-[10px] font-semibold text-emerald-700 hover:text-emerald-900 cursor-pointer"
                      >
                        {speakingIdx === idx ? <VolumeX className="w-3 h-3" /> : <Volume2 className="w-3 h-3" />}
                        <span>{speakingIdx === idx ? (lang === 'ta' ? 'நிறுத்து' : 'Stop') : (lang === 'ta' ? 'பேசு' : 'Speak')}</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ))}
            {isProcessing && (
              <div className="flex items-center gap-2 text-xs text-slate-500 px-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-emerald-600" />
                <span>{lang === 'ta' ? 'GIS கட்டளையைச் செயல்படுத்துகிறது...' : 'Interpreting GIS command...'}</span>
              </div>
            )}
          </div>

          {/* Voice Status Banner */}
          {voiceStatus && (
            <div className="px-3.5 py-1.5 bg-amber-50 border-t border-amber-200 text-[11px] text-amber-800 font-medium">
              {voiceStatus}
            </div>
          )}

          {/* Input & Mic Controls */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              executeCommand(inputText);
            }}
            className="p-3 bg-white border-t border-slate-200 flex items-center gap-2"
          >
            <button
              type="button"
              onClick={handleToggleRecording}
              title={isRecording ? 'Stop recording' : 'Start voice command'}
              className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 transition-colors cursor-pointer ${
                isRecording
                  ? 'bg-rose-600 text-white animate-pulse'
                  : 'bg-emerald-100 text-emerald-800 hover:bg-emerald-200'
              }`}
            >
              {isRecording ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
            </button>
            <input
              type="text"
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder={lang === 'ta' ? 'தமிழில் பேசவும் அல்லது தட்டச்சு செய்யவும்...' : 'Ask or speak a GIS command...'}
              className="flex-1 px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
            <button
              type="submit"
              disabled={!inputText.trim() || isProcessing}
              className="w-9 h-9 rounded-xl bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-white flex items-center justify-center shrink-0 cursor-pointer"
            >
              <Send className="w-4 h-4" />
            </button>
          </form>
        </div>
      )}

      {/* Floating Microphone Launcher Button */}
      <button
        onClick={() => setIsOpen((v) => !v)}
        title="Open GIS Voice AI Assistant"
        className="flex items-center gap-2.5 px-4 py-3 rounded-full bg-emerald-700 hover:bg-emerald-800 text-white shadow-xl border border-emerald-500/40 transition-colors cursor-pointer"
      >
        {isOpen ? <MessageSquare className="w-5 h-5" /> : <Mic className="w-5 h-5" />}
        <span className="text-xs font-bold tracking-wide">
          {isOpen
            ? (lang === 'ta' ? 'மூடு' : 'Hide GIS Assistant')
            : (lang === 'ta' ? 'குரல் GIS AI' : 'Voice GIS AI')}
        </span>
      </button>
    </div>
  );
}
