package io.github.nastiasydorchuk.studentportal.translation;

import com.google.cloud.translate.TranslateException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.Optional;
import java.util.function.BiFunction;
import java.util.function.Function;

// The one rule every translated section follows. Content is written in English; a translation is
// stored with a hash of the English it came from and redone only when that English changes.
// With translation disabled (no API key), a missing or outdated translation is served in English.
@Component
public class TranslationCache {
    private static final Logger logger = LoggerFactory.getLogger(TranslationCache.class);

    private final TranslationService translationService;
    private final SourceHasher hasher;

    public TranslationCache(TranslationService translationService, SourceHasher hasher) {
        this.translationService = translationService;
        this.hasher = hasher;
    }

    // Only visibleContent (what clients see) is hashed, so storage fields like id and language never
    // invalidate a translation. translateAndSave gets the English document and the hash to stamp it with.
    public <T> T localize(String language, T english, Object visibleContent,
                          Function<String, Optional<T>> findStored,
                          Function<T, String> storedHash,
                          BiFunction<T, String, T> translateAndSave) {
        if ("en".equals(language)) return english;

        String hash = hasher.hash(visibleContent);
        return findStored.apply(language)
                .filter(stored -> hash.equals(storedHash.apply(stored)))
                .orElseGet(() -> translationService.isEnabled() ? tryTranslate(language, english, hash, translateAndSave) : english);
    }

    // Caught here rather than per string in TranslationService: a fallback there would be saved as the
    // translation with a matching hash, and the page would stay in English until the English changed.
    // Here nothing is saved, so the next request tries again.
    private <T> T tryTranslate(String language, T english, String hash, BiFunction<T, String, T> translateAndSave) {
        try {
            return translateAndSave.apply(english, hash);
        } catch (TranslateException e) {
            logger.warn("Translation to '{}' failed, serving English: {}", language, e.getMessage());
            return english;
        }
    }
}
