type MotionComponents = {
  ScrollReveal: typeof import('./react-bits/ScrollReveal').default;
  GlareHover: typeof import('./react-bits/GlareHover').default;
};

const title = 'More life';
const emphasis = 'from the hardware you own.';

export default function ImpactIntro({
  paperUrl,
  motion,
}: {
  paperUrl: string;
  motion?: MotionComponents;
}) {
  const statistic = (
    <div className="impact-stat">
      <span>70–85%</span>
      <p>
        Share of a smartphone’s lifetime carbon footprint attributed to manufacturing in the research cited by{' '}
        <a href={paperUrl}>Junkyard Computing</a>.
      </p>
    </div>
  );

  return (
    <>
      <div>
        <p className="field-eyebrow" id="impact-label">Impact</p>
        {motion ? (
          <motion.ScrollReveal
            mode="enter"
            effect="fade"
            duration={0.72}
            baseOpacity={0.16}
            baseRotation={0}
            baseOffset={12}
            blurStrength={7}
            stagger={0.075}
          >
            {`${title} ${emphasis}`}
          </motion.ScrollReveal>
        ) : (
          <h2>{title} <em>{emphasis}</em></h2>
        )}
      </div>
      {motion ? (
        <motion.GlareHover
          className="impact-stat-panel"
          width="100%"
          borderRadius="14px"
          borderColor="#647268"
          glareColor="#e0bd81"
          glareOpacity={0.38}
          glareAngle={-56}
          glareSize={45}
          variant="twin"
          transitionDuration={1100}
          intro
        >
          {statistic}
        </motion.GlareHover>
      ) : (
        <div className="impact-stat-panel">{statistic}</div>
      )}
    </>
  );
}
