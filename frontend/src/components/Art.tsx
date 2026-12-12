export const series = (n: number) => Array.from({ length: n }, (_, i) => i);
export function Mark() {
  return (
    <svg viewBox="0 0 40 40" width="34" height="34" aria-hidden>
      {series(12).map((i) => (
        <ellipse
          key={i}
          cx="20"
          cy="10"
          rx="3.5"
          ry="9.7"
          fill="currentColor"
          transform={"rotate(" + 30 * i + " 20 20)"}
        />
      ))}
    </svg>
  );
}
export function Waves() {
  return (
    <svg
      aria-hidden
      className="waves"
      viewBox="0 0 1200 400"
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient id="silk">
          <stop stopColor="#9684ec" />
          <stop offset=".29" stopColor="#a7a0ea" stopOpacity=".04" />
          <stop offset=".66" stopColor="#b9a0e8" stopOpacity=".03" />
          <stop offset="1" stopColor="#9381f8" />
        </linearGradient>
      </defs>
      {series(49).map((i) => (
        <path
          key={i}
          d={
            "M-40 " +
            (100 + 4 * i) +
            " C125 " +
            (28 + 6 * i) +
            " 140 " +
            (380 - 6 * i) +
            " 416 222 S820 210 910 177 C1070 " +
            (170 + 5 * i) +
            " 1110 " +
            (-10 + 6 * i) +
            " 1240 " +
            (65 + 4 * i)
          }
          stroke="url(#silk)"
          fill="none"
          strokeWidth=".9"
        />
      ))}
    </svg>
  );
}
export function Art({ i }: { i: number }) {
  return (
    <svg
      aria-hidden
      viewBox="-40 -40 80 80"
      width="58"
      height="58"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.3"
    >
      {i === 0
        ? series(15).map((j) => (
            <ellipse
              key={j}
              rx="33"
              ry="14"
              transform={"rotate(" + 12 * j + ")"}
            />
          ))
        : i === 1
          ? series(12).map((j) => (
              <ellipse
                key={j}
                cy={-22 + j * 4}
                rx={16 + Math.sin(j * 0.54) * 9}
                ry="10"
                transform="rotate(35)"
              />
            ))
          : series(15).map((j) => (
              <rect
                key={j}
                x="-24"
                y="-24"
                width="48"
                height="48"
                rx="10"
                transform={
                  "rotate(" + j * 6 + ") scale(" + (1 - j * 0.046) + ")"
                }
              />
            ))}
    </svg>
  );
}
