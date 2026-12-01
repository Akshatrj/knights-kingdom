import ScrollStack, { ScrollStackItem } from './react-bits/ScrollStack';

const cards = [
  {
    label: 'Inference',
    title: 'Give old phones a new job.',
    description: 'Run quantized GGUF models on a compatible Android phone using Termux and llama.cpp.',
    href: '/docs/phone/',
    action: 'Check phone compatibility',
  },
  {
    label: 'Local API',
    title: 'Keep the conversation local.',
    description: 'Connect through an authenticated local API. The phone runs the model and the key stays outside the repository.',
    href: '/docs/',
    action: 'Read the documentation',
  },
  {
    label: 'Flight Recorder',
    title: 'See how each run performed.',
    description: 'Review latency and device readings, distinguish hardware runs from simulations, and export evidence as JSON or CSV.',
    href: '/docs/evidence/',
    action: 'Read the evidence log',
  },
  {
    label: 'Command Center',
    title: 'Manage phones from your Mac.',
    description: 'Find USB-connected devices, check available memory, and compare CPU thread settings on supported hardware.',
    href: '/download/',
    action: 'Get Command Center',
  },
];

function ProductCard({ card }: { card: typeof cards[number] }) {
  return (
    <article className="product-stack-copy">
      <p className="product-stack-label">{card.label}</p>
      <h3>{card.title}</h3>
      <p>{card.description}</p>
      <a href={card.href}>{card.action} <span aria-hidden="true">→</span></a>
    </article>
  );
}

export default function ProductStack({ animated = false }: { animated?: boolean }) {
  if (!animated) {
    return <div className="product-stack-static">{cards.map(card => <ProductCard key={card.label} card={card} />)}</div>;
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
        <ScrollStackItem key={card.label}>
          <ProductCard card={card} />
        </ScrollStackItem>
      ))}
    </ScrollStack>
  );
}
