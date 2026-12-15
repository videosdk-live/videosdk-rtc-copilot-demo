import React from "react";
import { roleLabel } from "../utils/common";

// The meeting and role come from the join link (see StartPage), so this only
// asks for a name.
export function MeetingDetailsScreen({
  meetingId,
  role,
  participantName,
  setParticipantName,
  onClickJoin,
}) {
  const canJoin = participantName.trim().length >= 3;

  return (
    <div className="flex flex-1 flex-col justify-center w-full md:p-[6px] sm:p-1 p-1.5">
      <div className="border border-solid border-gray-400 rounded-xl px-4 py-3 text-center">
        <p className="text-white text-base">{`Joining as ${roleLabel(role)}`}</p>
        <p className="text-xs text-gray-400 mt-1">{`Meeting ${meetingId}`}</p>
      </div>
      <input
        value={participantName}
        onChange={(e) => setParticipantName(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && canJoin && onClickJoin(meetingId)}
        placeholder="Enter your name"
        className="px-4 py-3 mt-5 bg-gray-650 rounded-xl text-white w-full text-center"
      />
      <button
        disabled={!canJoin}
        className={`w-full ${canJoin ? "bg-purple-350" : "bg-gray-650"} text-white px-2 py-3 rounded-xl mt-5`}
        onClick={() => onClickJoin(meetingId)}
      >
        Join meeting
      </button>
    </div>
  );
}
