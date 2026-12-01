import ScrollStack, { ScrollStackItem } from './react-bits/ScrollStack';

const cards = [
  {
    title: 'Calculate queue capacity',
    capture: 'queue-capacity',
    alt: 'Junkyard AI calculates the backlog under sustained load and the time needed to clear it.',
  },
  {
    title: 'Resolve conflicting documents',
    capture: 'policy-retrieval',
    alt: 'Junkyard AI proposes retrieval and citation rules for an offline assistant with conflicting policy versions.',
  },
  {
    title: 'Compare inference bottlenecks',
    capture: 'latency-analysis',
    alt: 'Junkyard AI calculates how faster prompt processing and faster decoding change total inference time.',
  },
  {
    title: 'Write a SQLite report',
    capture: 'database-query',
    alt: 'Junkyard AI writes a SQLite query ranking queues by failed jobs in the last 24 hours.',
  },
];

function ProductCard({ card }: { card: typeof cards[number] }) {
  const image = `/captures/${card.capture}.webp`;

  return (
    <article className="product-stack-example">
      <a href={image} target="_blank" rel="noopener" aria-label={`View full screenshot: ${card.title} (opens in a new tab)`}>
        <img src={image} alt={card.alt} width="2560" height="1440" loading="lazy" decoding="async" />
        <div className="product-stack-caption">
          <h3>{card.title}</h3>
          <span aria-hidden="true">View full size ↗</span>
        </div>
      </a>
    </article>
  );
}

export default function ProductStack({ animated = false }: { animated?: boolean }) {
  if (!animated) {
    return <div className="product-stack-static">{cards.map(card => <ProductCard key={card.capture} card={card} />)}</div>;
  }

  return (
    <ScrollStack
      useWindowScroll
      smoothScroll={false}
      stackPosition="17%"
      itemStackDistance={23}
      itemScale={0.065}
      tiltAmount={4}
      rotationAmount={3}
      holdDistance={330}
    >
      {cards.map(card => (
        <ScrollStackItem key={card.capture} itemClassName="product-stack-panel">
          <ProductCard card={card} />
        </ScrollStackItem>
      ))}
    </ScrollStack>
  );
}
