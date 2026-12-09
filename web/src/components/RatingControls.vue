<script setup>
import { ref, nextTick } from 'vue'
import { CATEGORIES, RATING_MODES, RATING_SOURCES } from '../utils/format.js'

defineProps({
  mode: String,
  source: String,
  discipline: String,
  level: String,
  system: String,
  query: String,
  minMatches: Boolean,
  detailed: Boolean,
})
const emit = defineEmits([
  'update:mode', 'update:source', 'update:discipline', 'update:level', 'update:system',
  'update:query', 'update:minMatches', 'update:detailed',
])

const modes = RATING_MODES
const sources = RATING_SOURCES

const disciplines = CATEGORIES.filter(c => c.group === 'discipline')
const levels = CATEGORIES.filter(c => c.group === 'level')
const systems = [
  { key: 'elo', label: 'Elo' },
  { key: 'points', label: 'Очки' },
]

// On narrow screens the search field collapses behind a magnifier button (see CSS).
const searchOpen = ref(false)
const searchInput = ref(null)
function toggleSearch() {
  searchOpen.value = !searchOpen.value
  if (searchOpen.value) nextTick(() => searchInput.value?.focus())
}
</script>

<template>
  <div class="controls">
    <div class="tabs tabs-wide tabs-mode">
      <button
        v-for="m in modes" :key="m.key"
        :class="{ active: mode === m.key }"
        @click="emit('update:mode', m.key)"
      >{{ m.label }}</button>
    </div>

    <!-- The cross-category rating over all tournaments, or over one source's only. -->
    <div v-if="mode === 'unified'" class="tabs tabs-wide">
      <button
        v-for="s in sources" :key="s.key"
        :class="{ active: source === s.key }"
        @click="emit('update:source', s.key)"
      >{{ s.label }}</button>
    </div>

    <!-- Discipline, level and Elo/points only mean something in the per-category tables:
         the cross-category rating is a single number over every match. -->
    <template v-if="mode === 'category'">
      <div class="tabs tabs-wide">
        <button
          v-for="d in disciplines" :key="d.key"
          :class="{ active: discipline === d.key }"
          @click="emit('update:discipline', d.key)"
        >{{ d.label }}</button>
      </div>

      <div class="tabs tabs-wide">
        <button
          v-for="l in levels" :key="l.key"
          :class="{ active: level === l.key }"
          @click="emit('update:level', level === l.key ? null : l.key)"
        >{{ l.label }}</button>
      </div>

      <div class="tabs tabs-wide">
        <button
          v-for="s in systems" :key="s.key"
          :class="{ active: system === s.key }"
          @click="emit('update:system', s.key)"
        >{{ s.label }}</button>
      </div>
    </template>

    <div class="controls-row">
      <div class="search-wrap" :class="{ open: searchOpen }">
        <button
          type="button" class="search-btn" :class="{ active: query }"
          @click="toggleSearch" aria-label="Поиск игрока"
        >🔍</button>
        <input
          ref="searchInput"
          type="search" placeholder="Поиск игрока…"
          :value="query"
          @input="emit('update:query', $event.target.value)"
        />
      </div>

      <label class="minm">
        <input
          type="checkbox"
          :checked="minMatches"
          @change="emit('update:minMatches', $event.target.checked)"
        />
        от 5 матчей
      </label>

      <!-- Phones hide the extra columns by default; this brings them back. -->
      <label class="minm detail-toggle">
        <input
          type="checkbox"
          :checked="detailed"
          @change="emit('update:detailed', $event.target.checked)"
        />
        Подробно
      </label>
    </div>
  </div>
</template>
