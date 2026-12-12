import type { ContextCardState } from "../types/subtitle";

/** Rètol tipus informatiu de TV: nom en negreta i descripció a sota.
 *  Fons semitransparent (també serveix sobre fons transparent, p. ex. OBS). */
export function ContextCardLowerThird({ card }: { card: ContextCardState }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex overflow-hidden rounded-md shadow-[0_8px_24px_rgba(0,0,0,0.45)] ${
        card.visible ? "animate-lower-third-in" : "animate-lower-third-out"
      }`}
    >
      <span className="w-1 shrink-0 bg-[#EF4444]" />
      <div className="bg-black/70 backdrop-blur-sm px-3 py-1.5">
        <p className="font-display text-[13px] sm:text-[15px] font-bold leading-tight text-white">
          {card.nom}
        </p>
        {card.descripcio && (
          <p className="text-[11px] sm:text-[12.5px] leading-snug text-white/80">
            {card.descripcio}
          </p>
        )}
      </div>
    </div>
  );
}
