"use client";

import { Pause, Play, Volume2, VolumeX } from "lucide-react";
import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type ChangeEvent,
} from "react";

import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Field";
import { formatTimestamp } from "@/lib/format";

const SPEEDS = [0.75, 1, 1.25, 1.5, 2] as const;

export interface AudioPlayerHandle {
  seekTo: (seconds: number, options?: { play?: boolean }) => void;
}

export interface AudioPlayerProps {
  src: string;
  title?: string;
  onTimeUpdate?: (currentTime: number, duration: number) => void;
  onPlayingChange?: (playing: boolean) => void;
}

/**
 * Custom controls over one `<audio>` element. The element stays mounted and
 * authoritative; every slider and transcript seek writes to its clock, and the
 * parent is notified on `timeupdate`.
 */
export const AudioPlayer = forwardRef<AudioPlayerHandle, AudioPlayerProps>(
  function AudioPlayer({ src, title, onTimeUpdate, onPlayingChange }, ref) {
    const audioRef = useRef<HTMLAudioElement>(null);
    const [playing, setPlaying] = useState(false);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);
    const [volume, setVolume] = useState(1);
    const [muted, setMuted] = useState(false);
    const [rate, setRate] = useState(1);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
      setCurrentTime(0);
      setDuration(0);
      setPlaying(false);
      setError(null);
    }, [src]);

    const notify = (element: HTMLAudioElement) => {
      const nextDuration = Number.isFinite(element.duration) ? element.duration : 0;
      setCurrentTime(element.currentTime);
      setDuration(nextDuration);
      onTimeUpdate?.(element.currentTime, nextDuration);
    };

    const setPlayingState = (next: boolean) => {
      setPlaying(next);
      onPlayingChange?.(next);
    };

    useImperativeHandle(
      ref,
      () => ({
        seekTo(seconds, options) {
          const audio = audioRef.current;
          if (!audio) return;
          const limit = Number.isFinite(audio.duration) ? audio.duration : seconds;
          audio.currentTime = Math.max(0, Math.min(seconds, limit));
          notify(audio);
          if (options?.play && audio.paused) {
            void audio.play().catch(() => {
              setError("Playback could not start. Try pressing Play again.");
            });
          }
        },
      }),
      // `notify` closes over the latest callback without being recreated per render.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [],
    );

    async function togglePlay() {
      const audio = audioRef.current;
      if (!audio) return;
      setError(null);
      if (audio.paused) {
        try {
          await audio.play();
        } catch {
          setError("Playback could not start. Check the recording and try again.");
        }
      } else {
        audio.pause();
      }
    }

    function seek(event: ChangeEvent<HTMLInputElement>) {
      const audio = audioRef.current;
      if (!audio) return;
      audio.currentTime = Number(event.target.value);
      notify(audio);
    }

    function changeVolume(value: number) {
      const audio = audioRef.current;
      if (!audio) return;
      audio.muted = false;
      audio.volume = value;
      setMuted(false);
      setVolume(value);
    }

    function toggleMute() {
      const audio = audioRef.current;
      if (!audio) return;
      audio.muted = !audio.muted;
      setMuted(audio.muted);
    }

    function changeRate(value: number) {
      const audio = audioRef.current;
      if (!audio) return;
      audio.playbackRate = value;
      setRate(value);
    }

    const progress = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

    return (
      <div className="space-y-4">
        <audio
          ref={audioRef}
          src={src}
          preload="metadata"
          className="hidden"
          data-testid="meeting-audio"
          onLoadedMetadata={() => {
            const audio = audioRef.current;
            if (audio) notify(audio);
          }}
          onDurationChange={() => {
            const audio = audioRef.current;
            if (audio) notify(audio);
          }}
          onTimeUpdate={() => {
            const audio = audioRef.current;
            if (audio) notify(audio);
          }}
          onPlay={() => setPlayingState(true)}
          onPause={() => setPlayingState(false)}
          onEnded={() => setPlayingState(false)}
          onError={() => setError("This recording could not be played by your browser.")}
        />

        <div className="flex flex-wrap items-center gap-3">
          <Button
            size="sm"
            onClick={togglePlay}
            aria-label={playing ? "Pause recording" : "Play recording"}
            className="size-10 rounded-full p-0"
          >
            {playing ? (
              <Pause aria-hidden="true" className="size-4" />
            ) : (
              <Play aria-hidden="true" className="ml-0.5 size-4" />
            )}
          </Button>

          <p className="font-mono text-xs text-muted tabular-nums" aria-live="off">
            <span className="font-semibold text-ink">{formatTimestamp(currentTime)}</span>
            <span aria-hidden="true"> / </span>
            <span className="sr-only">of</span>
            <span>{duration > 0 ? formatTimestamp(duration) : "--:--"}</span>
          </p>

          {title ? (
            <p className="min-w-0 flex-1 truncate text-xs text-muted" title={title}>
              {title}
            </p>
          ) : (
            <span className="flex-1" />
          )}

          <div className="flex items-center gap-2">
            <label htmlFor="playback-rate" className="sr-only">
              Playback speed
            </label>
            <Select
              id="playback-rate"
              value={rate}
              onChange={(event) => changeRate(Number(event.target.value))}
              className="h-9 w-auto text-xs"
            >
              {SPEEDS.map((speed) => (
                <option key={speed} value={speed}>
                  {speed}×
                </option>
              ))}
            </Select>

            <Button
              variant="ghost"
              size="sm"
              onClick={toggleMute}
              aria-label={muted ? "Unmute recording" : "Mute recording"}
              aria-pressed={muted}
            >
              {muted || volume === 0 ? (
                <VolumeX aria-hidden="true" className="size-4" />
              ) : (
                <Volume2 aria-hidden="true" className="size-4" />
              )}
            </Button>
            <label htmlFor="playback-volume" className="sr-only">
              Volume
            </label>
            <input
              id="playback-volume"
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={muted ? 0 : volume}
              onChange={(event) => changeVolume(Number(event.target.value))}
              className="h-2 w-20 cursor-pointer accent-accent"
              aria-valuetext={`${Math.round((muted ? 0 : volume) * 100)}%`}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="playback-position" className="sr-only">
            Seek recording
          </label>
          <input
            id="playback-position"
            type="range"
            min={0}
            max={duration || 0}
            step={0.1}
            value={Math.min(currentTime, duration || 0)}
            onChange={seek}
            disabled={duration === 0}
            className="h-2 w-full cursor-pointer accent-accent disabled:cursor-not-allowed"
            aria-valuetext={`${formatTimestamp(currentTime)} of ${
              duration > 0 ? formatTimestamp(duration) : "unknown duration"
            }`}
          />
          <div className="flex items-center justify-between text-[11px] text-faint">
            <span>{Math.round(progress)}% played</span>
            <span>{duration > 0 ? "Drag to seek" : "Loading duration…"}</span>
          </div>
        </div>

        {error ? (
          <p role="alert" className="rounded-lg border border-bad/30 bg-bad-soft px-3 py-2 text-xs text-bad">
            {error}
          </p>
        ) : null}
      </div>
    );
  },
);
