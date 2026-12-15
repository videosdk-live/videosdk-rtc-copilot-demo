import React, { useState } from "react";
import { toast } from "react-toastify";
import {
  ArrowTopRightOnSquareIcon,
  CheckIcon,
  ClipboardIcon,
} from "@heroicons/react/24/outline";
import { createMeeting, getToken } from "../../api";
import { joinRoles, meetingLink } from "../../utils/common";

function LinkRow({ label, optional, url }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="rounded-xl bg-gray-650 px-4 py-3">
      <p className="text-sm text-white font-medium">
        {label}
        {optional && <span className="ml-1 text-xs text-gray-400 font-normal">(optional)</span>}
      </p>
      <div className="mt-2 flex items-center gap-2">
        <p className="flex-1 truncate text-xs text-gray-400" title={url}>
          {url}
        </p>
        <button
          type="button"
          onClick={copy}
          aria-label={`Copy ${label} link`}
          className="rounded-lg p-2 hover:bg-gray-700"
        >
          {copied ? (
            <CheckIcon className="h-5 w-5 text-green-400" />
          ) : (
            <ClipboardIcon className="h-5 w-5 text-white" />
          )}
        </button>
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          aria-label={`Open ${label} link`}
          className="rounded-lg p-2 hover:bg-gray-700"
        >
          <ArrowTopRightOnSquareIcon className="h-5 w-5 text-white" />
        </a>
      </div>
    </div>
  );
}

export function StartPage() {
  const [meetingId, setMeetingId] = useState("");
  const [creating, setCreating] = useState(false);

  const create = async () => {
    setCreating(true);
    const token = await getToken();
    const { meetingId: id, err } = token
      ? await createMeeting({ token })
      : { meetingId: null, err: "Backend is not running (python server.py / npm start)" };
    setCreating(false);
    if (id) setMeetingId(id);
    else toast(`${err}`);
  };

  return (
    <div className="bg-gray-800 min-h-screen flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-2xl bg-gray-750 border border-gray-700 p-6">
        <h1 className="text-white text-2xl font-semibold text-center">Acme Copilot</h1>
        <p className="mt-1 text-sm text-gray-400 text-center">
          {meetingId
            ? `Meeting ${meetingId}: send each person their link`
            : "Create a meeting to get the join links"}
        </p>

        {meetingId ? (
          <>
            <div className="mt-6 flex flex-col gap-3">
              {joinRoles.map(({ role, label, optional }) => (
                <LinkRow
                  key={role}
                  label={label}
                  optional={optional}
                  url={meetingLink(meetingId, role)}
                />
              ))}
            </div>
            <button
              type="button"
              onClick={() => setMeetingId("")}
              className="mt-5 w-full text-sm text-gray-400 hover:text-white"
            >
              Create another meeting
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={create}
            disabled={creating}
            className="mt-6 w-full bg-purple-350 text-white px-2 py-3 rounded-xl disabled:opacity-60"
          >
            {creating ? "Creating…" : "Create meeting"}
          </button>
        )}
      </div>
    </div>
  );
}
