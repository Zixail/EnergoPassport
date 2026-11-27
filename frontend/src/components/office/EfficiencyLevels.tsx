import type { PostOfficeDetail } from '../../api/types';
import { ScoreValue } from '../ui/Score';

/** Индекс отделения рядом со средними по сети, макрорегиону, УФПС и когорте «близнецов». */
export function EfficiencyLevels({ office }: { office: PostOfficeDetail }) {
  const levels = office.efficiency_levels ?? [];
  if (levels.length === 0) {
    return null;
  }
  return (
    <div className="border-t border-post-border pt-4">
      <h3 className="text-xs font-bold text-post-black">Сравнение индекса энергоэффективности (0–100)</h3>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-post-border text-post-metal">
            <tr>
              <th className="py-1.5 pr-3 font-medium">Уровень</th>
              <th className="py-1.5 pr-3 font-medium">Общий</th>
              <th className="py-1.5 pr-3 font-medium">Тепло</th>
              <th className="py-1.5 font-medium">ЭЭ и вода</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-post-border">
            <tr className="bg-post-light/55 font-semibold text-post-black">
              <td className="py-2 pl-2 pr-3">Текущее отделение</td>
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
                <td className="py-2 pl-2 pr-3 text-post-black">
                  {level.name} <span className="text-post-metal">· {level.offices_count} ОПС</span>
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
