// The language of the interface. English is written in the code; lang.cpp has the other languages.
#pragma once
#include <string>
#include <vector>

struct Language { const char *code, *name; };
const std::vector<Language>& languages();
void set_language(const std::string& code);  // unknown: English
// The text in the chosen language, or the text itself where there is no translation. Never for what people named
// themselves: a song may be called "Home".
const char* tr(const char* s) __attribute__((format_arg(1)));
std::string tr(const std::string& s);
// For sorting: accents do not count.
std::string sort_text(const std::string& s);
