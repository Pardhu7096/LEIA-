// Original coastal illustration, deliberately separate from listing photography.
export function Coast() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 800 440"
      preserveAspectRatio="none"
      className="absolute bottom-0 right-0 w-full h-44 [mask-image:linear-gradient(transparent,black_26%)] sm:[mask-image:none] sm:w-[64%] sm:h-full -z-10"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#b8dcd7" />
          <stop offset=".64" stopColor="#ffebc8" />
        </linearGradient>
        <linearGradient id="sea" x2="0" y2="1">
          <stop stopColor="#87c7b7" />
          <stop offset="1" stopColor="#197b71" />
        </linearGradient>
        <linearGradient id="mist">
          <stop stopColor="#e5eee5" />
          <stop offset=".46" stopColor="#e5eee5" stopOpacity="0" />
        </linearGradient>
        <pattern id="glass" width="16" height="20" patternUnits="userSpaceOnUse">
          <rect width="16" height="20" fill="#faebcf" />
          <rect x="2" width="11" height="14" fill="#39776d" />
        </pattern>
      </defs>
      <path fill="url(#sky)" d="M0 0H800V440H0z" />
      <circle cx="461" cy="148" r="73" fill="#fff6d7" />
      <path fill="#9abcb0" d="M0 245Q120 130 232 200T435 213L550 167Q615 126 700 190L800 155V280H0" />
      <path fill="#528f80" d="M0 255L245 228 392 247Q555 221 587 185T800 119V280H0" />
      <path fill="url(#sea)" d="M0 256H800V440H0z" />
      <path fill="#f5dfbc" d="M782 252Q288 276 579 318T219 440H800Z" />
      <path
        fill="none"
        stroke="#f9f5dd"
        strokeWidth="4"
        d="M721 254Q282 282 566 321T150 440M285 316h97m-40-32h85m-205 61h182m-37 20h132"
      />
      <path
        stroke="#154c41"
        strokeWidth="3"
        fill="none"
        d="M313 98q14-4 23 8 4-15 19-16m12 33q9-3 15 6 3-10 13-11"
      />
      <path fill="#286653" d="M256 440Q625 362 606 306Q715 192 800 212V440" />
      <path fill="#dbac70" d="M578 211L683 167V92L800 48V351H578Z" />
      <path fill="url(#glass)" d="M692 105H800V324H692zM533 218H800V345H533Z" />
      <path
        fill="#fff2d6"
        d="M678 90L800 59V86L678 112ZM510 203L800 149V177L510 224ZM510 260L800 220V244L510 277ZM510 315L800 291V318L510 337Z"
      />
      <path stroke="#174d40" strokeWidth="8" d="M514 224L800 177M514 277L800 244M514 337L800 318" />
      {[477, 631, 751].map((x, i) => (
        <g
          key={x}
          transform={`translate(${x} ${[318, 295, 180][i]}) scale(${[0.66, 0.52, 1][i]})`}
          fill="#123f37"
        >
          <path d="M0 0Q10 60-8 156H6Q18 60 4 0M0 0Q-66-26-84 34Q-47 9 0 0Q-44 22-34 68Q-15 24 0 0Q45 16 56 55Q68 9 0 0Q35-35 82-9Q48-56 0 0Q-4-64-65-62Q-9-32 0 0" />
        </g>
      ))}
      <path fill="#123f37" d="M300 440Q330 370 411 415Q428 357 523 392Q572 311 656 364Q740 309 800 339V440" />
      <path fill="url(#mist)" d="M0 0H800V440H0z" />
    </svg>
  );
}
