<script lang="ts">
	import CalendarHeatmap from '#lib/components/Chart/CalendarHeatmap.svelte';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDate } from '#lib/utils/datetime.js';

	const currentYear = new Date().getFullYear();
	let selectedDate = $state<string | null>(null);
	let selectedValue = $state<number | null>(null);

	// Sample data: this page only demonstrates the chart
	function generateSampleData(year: number): Array<[string, number]> {
		const data: Array<[string, number]> = [];
		const startDate = new Date(year, 0, 1);
		const endDate = new Date(year, 11, 31);

		for (let d = new Date(startDate); d <= endDate; d.setDate(d.getDate() + 1)) {
			const dateStr = d.toISOString().split('T')[0];
			const value = Math.floor(Math.random() * 10); // Random value 0-9
			data.push([dateStr, value]);
		}

		return data;
	}

	const sampleData = generateSampleData(currentYear);

	function handleDateClick(date: string, value: number) {
		selectedDate = date;
		selectedValue = value;
	}
</script>

<main class="p-8 space-y-8">
	<div>
		<h1 class="text-3xl font-bold mb-2">Calendar Activity Heatmap</h1>
		<p class="text-surface-600-400 mb-8">
			Experimental calendar heatmap using ECharts 6 - GitHub-style activity visualization
		</p>
	</div>

	<div class="bg-surface-50-950 rounded-lg shadow p-6">
		<CalendarHeatmap
			name="current_year"
			data={sampleData}
			year={currentYear}
			title="Current Year Activity ({currentYear})"
			height="h-80"
			onDateClick={handleDateClick}
		/>
	</div>

	<div class="bg-surface-50-950 rounded-lg p-6">
		<h3 class="text-lg font-semibold mb-3">Selected Date Info</h3>
		{#if selectedDate}
			<div class="space-y-2">
				<p>
					<span class="font-medium">Date:</span>
					{formatDate(new Date(selectedDate), false, getLocale())}
				</p>
				<p><span class="font-medium">Activity Value:</span> {selectedValue}</p>
				<p>
					<span class="font-medium">Day of Week:</span>
					{new Date(selectedDate).toLocaleDateString('en-US', { weekday: 'long' })}
				</p>
			</div>
		{:else}
			<p class="text-surface-600-400">Click on a date in the calendar to see details</p>
		{/if}
	</div>
</main>
