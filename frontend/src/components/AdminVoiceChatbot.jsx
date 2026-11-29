import React, { useState, useRef, useEffect } from 'react';
import {
  Mic, MicOff, Send, X, Trash2, Volume2, VolumeX,
  Loader2, Sparkles, MessageSquare
} from 'lucide-react';
import { api } from '../services/api';

const SUGGESTED_COMMANDS = [
  'Show all paddy cultivation villages',
  'Display disease-affected parcels',
  'Show high-risk agricultural areas',
  'Show all unverified field photographs',
  'Show disease-affected parcels in Sivagiri',
  'Only show paddy fields',
  'Toggle disease heatmap',
  'Reset all filters'
];

export default function AdminVoiceChatbot({
  selectedFilters = {},
  onApplyGisCommand = () => {}
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text: 'Hello Officer. Ask me by voice or text to filter villages, crops, disease-affected parcels, or zoom the GIS map.',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);
  const [inputText, setInputText] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [voiceStatus, setVoiceStatus] = useState('');

  const mediaRecorderRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recognitionRef = useRef(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, isProcessing]);

  const speakText = (text) => {
    if (!ttsEnabled || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = 'en-IN';
      utterance.rate = 1.02;
      window.speechSynthesis.speak(utterance);
    } catch (e) {
      console.warn('SpeechSynthesis unavailable:', e);
    }
  };

  const executeCommand = async (commandText) => {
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
      const res = await api.adminGisChat(trimmed, selectedFilters, historyPayload);

      onApplyGisCommand({
        filters: res.applied_filters,
        heatmapEnabled: res.heatmap_enabled,
        mapCenter: res.map_center,
        action: res.action
      });

      const replyText = res.reply || 'GIS filters updated.';
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: replyText,
          meta: res.parser === 'groq-llm' ? 'Groq LLM' : 'GIS NLU',
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);
      speakText(replyText);
    } catch (err) {
      console.error('GIS chat error:', err);
      const errText = 'Unable to process that GIS command right now. Please try again or use the filter bar.';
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
  };

  const startBrowserSpeechFallback = () => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceStatus('Voice input is not supported in this browser. Please type your command.');
      setIsRecording(false);
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.lang = 'en-IN';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || '';
      setIsRecording(false);
      if (transcript) {
        executeCommand(transcript);
      }
    };
    recognition.onerror = () => {
      setIsRecording(false);
      setVoiceStatus('Microphone permission denied or speech not recognized. You can type below.');
    };
    recognition.onend = () => {
      setIsRecording(false);
    };
    recognitionRef.current = recognition;
    recognition.start();
    setVoiceStatus('Listening via browser speech recognition...');
  };

  const handleToggleRecording = async () => {
    if (isRecording) {
      setIsRecording(false);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.stop();
      }
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch (_) {}
      }
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      startBrowserSpeechFallback();
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      audioChunksRef.current = [];
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const audioBlob = new Blob(audioChunksRef.current, { type: 'audio/webm' });
        if (audioBlob.size < 500) {
          setVoiceStatus('Audio too short. Please hold/speak clearly.');
          return;
        }
        setIsProcessing(true);
        setVoiceStatus('Transcribing with Whisper...');
        try {
          const sttRes = await api.transcribeVoice(audioBlob, 'en');
          if (sttRes && sttRes.status === 'success' && sttRes.text) {
            setIsProcessing(false);
            await executeCommand(sttRes.text);
          } else {
            setIsProcessing(false);
            setVoiceStatus(sttRes?.message || 'Whisper unavailable; switching to browser speech...');
            startBrowserSpeechFallback();
          }
        } catch (err) {
          setIsProcessing(false);
          setVoiceStatus('Transcription failed. Please type your command.');
        }
      };

      recorder.start();
      setIsRecording(true);
      setVoiceStatus('Recording voice command... Click mic again to stop.');
    } catch (err) {
      console.warn('Mic access error:', err);
      setVoiceStatus('Microphone permission blocked. Falling back to text input.');
      setIsRecording(false);
    }
  };

  const handleClear = () => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setMessages([
      {
        role: 'assistant',
        text: 'Conversation cleared. Ready for your next GIS voice or text command.',
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);
    setVoiceStatus('');
  };

  return (
    <div className="fixed bottom-5 right-5 z-[1200] flex flex-col items-end gap-3">
      {isOpen && (
        <div className="w-[360px] sm:w-[410px] max-h-[560px] bg-white rounded-3xl shadow-2xl border border-slate-200 flex flex-col overflow-hidden">
          {/* Header */}
          <div className="bg-slate-900 text-white px-4 py-3 flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-emerald-600 flex items-center justify-center">
                <Sparkles className="w-4 h-4 text-white" />
              </div>
              <div>
                <h4 className="text-sm font-bold leading-tight">GIS Voice AI Assistant</h4>
                <p className="text-[11px] text-slate-300">Whisper STT + Groq Command Interpreter</p>
              </div>
            </div>
            <div className="flex items-center gap-1">
              <button
                onClick={() => setTtsEnabled((v) => !v)}
                title={ttsEnabled ? 'Mute voice response' : 'Enable voice response'}
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white cursor-pointer"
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
            {SUGGESTED_COMMANDS.map((cmd) => (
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
                  <div className={`mt-1 text-[10px] flex items-center gap-2 ${m.role === 'user' ? 'text-emerald-100' : 'text-slate-400'}`}>
                    <span>{m.timestamp}</span>
                    {m.meta && <span className="font-semibold text-emerald-700">{m.meta}</span>}
                  </div>
                </div>
              </div>
            ))}
            {isProcessing && (
              <div className="flex items-center gap-2 text-xs text-slate-500 px-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-emerald-600" />
                <span>Interpreting GIS command...</span>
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
                  ? 'bg-rose-600 text-white'
                  : 'bg-emerald-100 text-emerald-800 hover:bg-emerald-200'
              }`}
            >
              {isRecording ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
            </button>
            <input
              type="text"
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder="Ask or speak a GIS command..."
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
          {isOpen ? 'Hide GIS Assistant' : 'Voice GIS AI'}
        </span>
      </button>
    </div>
  );
}
