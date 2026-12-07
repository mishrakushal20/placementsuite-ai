import { render, screen } from '@testing-library/react';
import App from './App';

test('renders PlacementSuite AI landing page', () => {
  render(<App />);

  const heading = screen.getByRole('heading', {
    name: /Rehearse the interview before it counts/i,
  });

  expect(heading).toBeInTheDocument();
});

test('renders the Start practising button', () => {
  render(<App />);

  const startButton = screen.getByRole('link', {
    name: /Start practising/i,
  });

  expect(startButton).toBeInTheDocument();
  expect(startButton).toHaveAttribute('href', '#/register');
});