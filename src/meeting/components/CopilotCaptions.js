import React from "react";
import { useMeetingAppContext } from "../../MeetingAppContextDef";
import { participantRoles } from "../../utils/common";

// Live captions over the video from the copilot's Sarvam transcript.
// Only the underwriter receives the transcript; the CC button turns them on/off.
const SPEAKER = {
  [participantRoles.UNDERWRITER]: { text: "You", className: "text-purple-550" },
  [participantRoles.STUDENT]: { text: "Student", className: "text-green-550" },
  [participantRoles.COAPPLICANT]: { text: "Co-applicant", className: "text-yellow-400" },
};
const MAX_LINES = 2;

export function CopilotCaptions() {
  const { copilotTurns, captionsOn } = useMeetingAppContext();
  const lines = copilotTurns.slice(-MAX_LINES);
  if (!captionsOn || lines.length === 0) return null;

  return (
    <div
      aria-live="polite"
      aria-label="Live captions"
      className="pointer-events-none absolute inset-x-0 bottom-4 z-10 flex justify-center px-4"
    >
      <div className="max-w-3xl rounded-lg bg-black/70 px-4 py-2 flex flex-col gap-1">
        {lines.map((turn) => {
          const speaker = SPEAKER[turn.role] || { text: turn.name, className: "text-gray-300" };
          return (
            <p
              key={turn.id}
              className={`text-base leading-snug text-white ${turn.complete ? "" : "opacity-80"}`}
            >
              <span className={`font-semibold mr-2 ${speaker.className}`}>{speaker.text}</span>
              {turn.text}
            </p>
          );
        })}
      </div>
    </div>
  );
}
