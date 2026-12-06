import type { Meta, StoryObj } from '@storybook/react-vite'
import { CommandFeedback, EmptyFindings, HistoricalBanner, Quality, StreamStatus } from './Status'
import '../styles.css'
const meta = {
  title: 'Operator/Consequential states',
  component: Quality,
  decorators: [
    (Story) => (
      <div
        style={{
          maxWidth: 550,
          margin: '32px auto',
          padding: 20,
          background: '#1a201d',
        }}
      >
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof Quality>
export default meta
type Story = StoryObj<typeof meta>
export const StaleTelemetry: Story = { args: { source: 'gnss', ageMs: 15800 } }
export const UncertainPosition: Story = {
  args: { source: 'estimated', ageMs: 350 },
}
export const PendingCommand: Story = {
  render: () => <CommandFeedback status="accepted" reason="Awaiting simulator application" />,
}
export const RejectedCommand: Story = {
  render: () => <CommandFeedback status="rejected" reason="The asset link is unavailable" />,
}
export const DisconnectedStream: Story = {
  render: () => <StreamStatus status="disconnected" />,
}
export const NoFindings: Story = { render: () => <EmptyFindings /> }
export const ReplayMode: Story = {
  render: () => <HistoricalBanner onLive={() => history.back()} />,
}
