<script setup>
import { ref, computed } from 'vue'
import PlayerMatchLog from './PlayerMatchLog.vue'
import { surnameFirst, categoryLabel, plural, RATING_SOURCES } from '../utils/format.js'
import { useLazyRows } from '../utils/useLazyRows.js'

const props = defineProps({
  rows: { type: Array, required: true },
  sortKey: String,
  sortDir: Number,
  confirmAt: { type: Number, default: 10 },
  detailed: { type: Boolean, default: false },
  source: { type: String, default: 'all' },
})

const sourceLabel = computed(() => RATING_SOURCES.find(s => s.key === props.source)?.label ?? props.source)
const emit = defineEmits(['sort'])

const { visible, remaining, more, total } = useLazyRows(computed(() => props.rows))

const openName = ref(null)
function toggle(name) {
  openName.value = openName.value === name ? null : name
}

const columns = [
  { key: 'rank', label: '#' },
  { key: 'name', label: 'Игрок' },
  { key: 'category', label: 'Категория', short: 'Кат.' },
  { key: 'rating', label: 'Рейтинг' },
  { key: 'progress', label: 'До следующей', cls: 'hide-m' },
  { key: 'matches', label: 'Матчи', cls: 'hide-m' },
  { key: 'wl', label: 'В–П', cls: 'hide-m' },
  { key: 'winrate', label: '% побед' },
  { key: 'form', label: 'Форма', cls: 'hide-m' },
]

const pct = winrate => Math.round(winrate * 100)

// How much rating is still missing for the next category; null at the top of the ladder.
const toNext = u => u.next_floor != null ? Math.max(0, Math.round(u.next_floor - u.rating)) : null

// A provisional rating can't be promoted yet, so show what it's waiting for instead.
const toConfirm = u => {
  const left = Math.max(0, props.confirmAt - u.matches)
  return `ещё ${left} ${plural(left, ['матч', 'матча', 'матчей'])}`
}
</script>

<template>
  <p class="category-caption">
    Один рейтинг на все дисциплины и уровни<template v-if="source !== 'all'"> — только по турнирам
    «{{ sourceLabel }}»: свой старт и свои категории, остальные турниры не влияют</template>. Серая категория — ещё не присвоена
    (меньше {{ confirmAt }} матчей). Как всё считается — по кнопке «?» вверху страницы.
  </p>

  <div class="table-wrap" :class="{ detailed }">
    <table>
      <thead>
        <tr>
          <th
            v-for="c in columns" :key="c.key"
            :class="[c.cls, { sorted: sortKey === c.key }]"
            @click="emit('sort', c.key)"
          >
            <span :class="{ 'hide-m': c.short }">{{ c.label }}</span>
            <span v-if="c.short" class="only-m">{{ c.short }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <template v-for="(r, i) in visible" :key="r.p.name">
          <tr class="player-row" @click="toggle(r.p.name)">
            <td class="rank num">{{ i + 1 }}</td>
            <td class="name">{{ surnameFirst(r.p.name) }}</td>
            <td>
              <span class="cat" :class="['cat-' + r.u.category, r.u.status]">
                {{ categoryLabel(r.u) }}
              </span>
            </td>
            <td class="num rating-val">{{ Math.round(r.u.rating) }}</td>
            <td class="num hide-m">
              <span v-if="r.u.provisional" class="to-next">{{ toConfirm(r.u) }}</span>
              <template v-else>
                <span class="bar-bg"><span class="bar" :style="{ width: r.u.progress * 100 + '%' }"></span></span>
                <span v-if="toNext(r.u) !== null" class="to-next">{{ r.u.next_category }} −{{ toNext(r.u) }}</span>
                <span v-else class="to-next">верх</span>
              </template>
            </td>
            <td class="num hide-m">{{ r.s.matches }}</td>
            <td class="num hide-m">{{ r.s.wins }}–{{ r.s.losses }}</td>
            <td class="num">
              <span class="bar-bg hide-m"><span class="bar" :style="{ width: pct(r.s.winrate) + '%' }"></span></span>
              {{ pct(r.s.winrate) }}%
            </td>
            <td class="hide-m">
              <span
                v-for="(x, j) in r.s.form.slice(-5)" :key="j"
                class="chip" :class="x"
              >{{ x === 'W' ? 'В' : 'П' }}</span>
            </td>
          </tr>
          <tr v-if="openName === r.p.name" class="detail">
            <td colspan="9"><PlayerMatchLog :player="r.p" unified :rating="r.u" :source="source" :confirm-at="confirmAt" /></td>
          </tr>
        </template>

        <tr v-if="remaining" class="more-row">
          <td colspan="9">
            <div class="more-wrap">
              <button type="button" class="more-btn" @click="more">
                Показать ещё {{ Math.min(remaining, 40) }} из {{ remaining }}
              </button>
            </div>
          </td>
        </tr>

        <tr v-if="!total">
          <td colspan="9" class="empty">Никого не найдено</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
