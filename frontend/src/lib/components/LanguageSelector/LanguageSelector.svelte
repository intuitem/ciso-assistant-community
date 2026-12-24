<script lang="ts">
    import { getLocale, isLocale, locales, setLocale } from '#paraglide/runtime.js';
    import { LOCALE_MAP, language, defaultLangLabels } from '#lib/utils/locales.js';
    import { m } from '#paraglide/messages.js';

    function changeLanguage(value: string) {
        if (isLocale(value) && value !== getLocale()) {
            void setLocale(value);
        }
    }
</script>


<label
    class="relative inline-flex items-center gap-2 rounded-lg px-3 py-2
           hover:bg-surface-100-800
           focus-within:ring-2 focus-within:ring-primary-500"
>
    <i class="fa-solid fa-language" aria-hidden="true"></i>

    <span class="text-sm font-medium uppercase" aria-hidden="true">
        {getLocale()}
    </span>

    <i class="fa-solid fa-chevron-down text-xs" aria-hidden="true"></i>

    <select
        class="absolute inset-0 h-full w-full cursor-pointer opacity-0"
        aria-label={m.language()}
        value={getLocale()}
        onchange={(event) => changeLanguage(event.currentTarget.value)}
    >
        {#each locales as lang}
            <option value={lang} lang={lang}>
                {defaultLangLabels[lang]} ({language[LOCALE_MAP[lang].name]})
            </option>
        {/each}
    </select>
</label>