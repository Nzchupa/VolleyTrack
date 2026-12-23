import { useEffect, useState } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { lineupsApi, teamsApi, type Lineup } from "@/lib/api";
import { formatClock } from "@/lib/format";

import { frameAt } from "./overlayFrames";

// Zones as seen from behind the team's own end line: front row 4-3-2, back row 5-6-1.
// DE: Zonen von hinter der eigenen Grundlinie: vorne 4-3-2, hinten 5-6-1.
const GRID: string[][] = [
  ["4", "3", "2"],
  ["5", "6", "1"],
];

interface LineupPanelProps {
  videoId: string;
  fps: number;
  currentTime: number;
}

type Zones = Record<string, string>;

const EMPTY: Zones = { "1": "", "2": "", "3": "", "4": "", "5": "", "6": "" };

export function LineupPanel({ videoId, fps, currentTime }: LineupPanelProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [teamId, setTeamId] = useState("");
  const [zones, setZones] = useState<Zones>(EMPTY);
  const [libero, setLibero] = useState("");
  // Null: from the start of the video. A later set keeps the frame it was given.
  // DE: Null: ab Videobeginn. Ein späterer Satz behält seinen Frame.
  const [startFrame, setStartFrame] = useState<number | null>(null);
  const [editing, setEditing] = useState<string | null>(null);

  const teams = useQuery({ queryKey: ["teams"], queryFn: teamsApi.list });
  const lineups = useQuery({
    queryKey: ["lineups", videoId],
    queryFn: () => lineupsApi.list(videoId),
  });

  useEffect(() => {
    if (!teamId && teams.data?.length) {
      setTeamId(
        teams.data.find((team) => team.is_mine)?.id ?? teams.data[0].id,
      );
    }
  }, [teams.data, teamId]);

  function edit(lineup: Lineup) {
    setTeamId(lineup.team_id);
    setZones({
      ...EMPTY,
      ...Object.fromEntries(
        Object.entries(lineup.zones).map(([z, n]) => [z, String(n)]),
      ),
    });
    setLibero(lineup.libero != null ? String(lineup.libero) : "");
    setStartFrame(lineup.from_frame > 0 ? lineup.from_frame : null);
    setEditing(lineup.id);
    setOpen(true);
  }

  function add() {
    setZones(EMPTY);
    setLibero("");
    setStartFrame(null);
    setEditing(null);
    setOpen(true);
  }

  const now = frameAt(currentTime, fps);

  const refresh = () => {
    for (const key of ["lineups", "positions", "overlay", "tracks", "track-edits", "rallies"]) {
      void queryClient.invalidateQueries({ queryKey: [key, videoId] });
    }
    // The server's jersey number on the scoreboard comes from the lineup.
    // DE: Die Nummer des Aufschlägers am Spielstand kommt aus der Aufstellung.
    void queryClient.invalidateQueries({ queryKey: ["score"] });
  };

  function report(applied: {
    slots: Record<string, unknown>;
    missing_zones: string[];
  }) {
    const count = Object.keys(applied.slots).length;
    if (applied.missing_zones.length > 0) {
      toast.warning(
        t("lineup.partly", { count, zones: applied.missing_zones.join(", ") }),
      );
    } else {
      toast.success(t("lineup.applied", { count }));
    }
  }

  const save = useMutation({
    mutationFn: () =>
      lineupsApi.save(videoId, {
        team_id: teamId,
        from_frame: startFrame ?? 0,
        replaces: editing,
        zones: Object.fromEntries(
          Object.entries(zones).map(([zone, value]) => [
            zone,
            value ? Number(value) : null,
          ]),
        ),
        libero: libero ? Number(libero) : null,
      }),
    onSuccess: (result) => {
      report(result.applied);
      refresh();
      setOpen(false);
    },
    onError: (error) => toast.error(error.message),
  });

  const reapply = useMutation({
    mutationFn: (id: string) => lineupsApi.apply(id),
    onSuccess: (result) => {
      report(result.applied);
      refresh();
    },
    onError: (error) => toast.error(error.message),
  });

  const remove = useMutation({
    mutationFn: (id: string) => lineupsApi.remove(id),
    onSuccess: (_result, id) => {
      if (id === editing) {
        setOpen(false);
      }
      refresh();
    },
    onError: (error) => toast.error(error.message),
  });

  const teamName = (id: string) =>
    teams.data?.find((team) => team.id === id)?.name ?? "—";
  const filled = Object.values(zones).filter(Boolean).length;

  return (
    <div className="space-y-2 rounded-lg border border-border bg-card p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{t("lineup.title")}</span>
        {!open && (
          <Button size="sm" variant="outline" onClick={add}>
            {t("lineup.add")}
          </Button>
        )}
      </div>

      {lineups.data?.map((lineup) => (
        <div key={lineup.id} className="flex flex-wrap items-center justify-end gap-1 text-sm">
          <button
            type="button"
            className="min-w-0 basis-full break-words text-left hover:underline"
            onClick={() => edit(lineup)}
          >
            {teamName(lineup.team_id)} ·{" "}
            {lineup.from_frame > 0
              ? t("lineup.fromTime", {
                  time: formatClock(lineup.from_frame / fps),
                })
              : t("lineup.fromStart")}
          </button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => reapply.mutate(lineup.id)}
          >
            {t("lineup.reapply")}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            aria-label={t("lineup.delete")}
            onClick={() => remove.mutate(lineup.id)}
          >
            <X size={14} />
          </Button>
        </div>
      ))}

      {open && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">{t("lineup.hint")}</p>
          <Select
            value={teamId}
            onChange={(event) => setTeamId(event.target.value)}
          >
            {teams.data?.map((team) => (
              <option key={team.id} value={team.id}>
                {team.name}
              </option>
            ))}
          </Select>
          <div className="rounded-md border border-border p-2">
            <div className="mb-1 text-center text-xs text-muted-foreground">
              {t("lineup.net")}
            </div>
            {GRID.map((row) => (
              <div key={row.join()} className="grid grid-cols-3 gap-1 py-0.5">
                {row.map((zone) => (
                  <label
                    key={zone}
                    className="space-y-0.5 text-center text-xs text-muted-foreground"
                  >
                    <span>{zone}</span>
                    <Input
                      type="number"
                      min={1}
                      max={99}
                      inputMode="numeric"
                      aria-label={t("lineup.zone", { zone })}
                      className="px-1 text-center"
                      value={zones[zone]}
                      onChange={(event) =>
                        setZones({ ...zones, [zone]: event.target.value })
                      }
                    />
                  </label>
                ))}
              </div>
            ))}
          </div>
          <label className="flex items-center gap-2 text-sm">
            <span className="flex-1">{t("lineup.libero")}</span>
            <Input
              type="number"
              min={1}
              max={99}
              inputMode="numeric"
              className="w-20 text-center"
              value={libero}
              onChange={(event) => setLibero(event.target.value)}
            />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={startFrame !== null}
              onChange={(event) =>
                setStartFrame(event.target.checked ? now : null)
              }
            />
            {t("lineup.laterSet", { time: formatClock((startFrame ?? now) / fps) })}
          </label>
          {startFrame !== null && startFrame !== now && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setStartFrame(now)}
            >
              {t("lineup.takeNow")}
            </Button>
          )}
          {/* Stacked: the side column is only ~220 px wide on desktop.
              DE: Untereinander: die Seitenspalte ist am Desktop nur ~220 px breit. */}
          <div className="grid gap-2">
            <Button
              className="w-full"
              disabled={!teamId || filled === 0 || save.isPending}
              onClick={() => save.mutate()}
            >
              {t("lineup.save")}
            </Button>
            <Button variant="outline" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
