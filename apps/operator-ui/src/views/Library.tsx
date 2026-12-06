import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Copy, MapPinned, Plus } from "lucide-react";
import { api } from "../features/api";
import { distance, errorText, type Mission } from "../features/models";
import { Panel } from "../components/Panel";
import { Notice } from "../components/Status";
export default function Library({
  missions,
  writable,
  onSelect,
}: {
  missions: Mission[];
  writable: boolean;
  onSelect: (m: string) => void;
}) {
  const [name, setName] = useState(""),
    qc = useQueryClient();
  const create = useMutation({
    mutationFn: (m?: Mission) =>
      api<Mission>(
        "/missions",
        "POST",
        m
          ? { name: m.name + " copy", route: m.route, scenario: m.scenario }
          : { name: name.trim() },
      ),
    onSuccess: async (m) => {
      await qc.invalidateQueries({ queryKey: ["missions"] });
      onSelect(m.id);
    },
  });
  return (
    <div className="library-grid">
      <Panel title="Saved missions" kicker="Mission library">
        <div className="mission-list">
          {missions.map((m) => (
            <div key={m.id}>
              <span className="asset-glyph">
                <MapPinned size={24} />
              </span>
              <button className="mission-link" onClick={() => onSelect(m.id)}>
                <strong>{m.name}</strong>
                <small>
                  Plan v{m.revision} · {m.route.length} waypoints ·{" "}
                  {distance(m.length_m)}
                </small>
              </button>
              <button
                className="icon-btn"
                disabled={!writable || create.isPending}
                aria-label={"Duplicate " + m.name}
                onClick={() => create.mutate(m)}
              >
                <Copy size={15} />
              </button>
              <button
                className="icon-btn"
                aria-label={"Open " + m.name}
                onClick={() => onSelect(m.id)}
              >
                <ArrowUpRight size={16} />
              </button>
            </div>
          ))}
        </div>
      </Panel>
      <Panel title="Create mission">
        <form
          className="panel-body"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate(undefined);
          }}
        >
          <label className="form-field">
            Mission name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={100}
              placeholder="e.g. East approach inspection"
              required
            />
          </label>
          <label className="form-field">
            Terrain site
            <select>
              <option>Riverside Bridge</option>
            </select>
          </label>
          <button
            className="primary"
            disabled={!name.trim() || !writable || create.isPending}
          >
            <Plus size={15} />
            Create mission
          </button>
        </form>
        {create.error && <Notice>{errorText(create.error)}</Notice>}
      </Panel>
    </div>
  );
}
