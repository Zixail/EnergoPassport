import type { PostOfficeDetail } from '../../api/types';
import { ScoreValue } from '../ui/Score';

/** Индекс отделения рядом со средними по сети, макрорегиону, УФПС и когорте «близнецов». */
export function EfficiencyLevels({ office }: { office: PostOfficeDetail }) {
  const levels = office.efficiency_levels ?? [];
  if (levels.length === 0) {
    return null;
  }
  return (
    <div className="rounded-xl border border-slate-200 p-3.5">
      <h3 className="text-xs font-semibold uppercase text-slate-500">Индекс эффективности 0–100</h3>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-slate-500">
            <tr>
              <th className="py-1.5 pr-3 font-medium">Уровень</th>
              <th className="py-1.5 pr-3 font-medium">Общий</th>
              <th className="py-1.5 pr-3 font-medium">Тепло</th>
              <th className="py-1.5 font-medium">ЭЭ и вода</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            <tr className="bg-post-light/60 font-semibold">
              <td className="py-2 pr-3">Это отделение</td>
              <td className="py-2 pr-3">
                <ScoreValue score={office.efficiency_score} />
              </td>
              <td className="py-2 pr-3">
                <ScoreValue score={office.heat_efficiency_score} />
              </td>
              <td className="py-2">
                <ScoreValue score={office.other_resources_efficiency_score} />
              </td>
            </tr>
            {levels.map((level) => (
              <tr key={level.level}>
                <td className="py-2 pr-3">
                  {level.name} <span className="text-slate-400">· {level.offices_count} ОПС</span>
                </td>
                <td className="py-2 pr-3">
                  <ScoreValue score={level.efficiency_score} />
                </td>
                <td className="py-2 pr-3">
                  <ScoreValue score={level.heat_efficiency_score} />
                </td>
                <td className="py-2">
                  <ScoreValue score={level.other_resources_efficiency_score} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
