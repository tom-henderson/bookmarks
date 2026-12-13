<?php

declare(strict_types=1);

final class BookmarksSyncExtension extends Minz_Extension {
	private const OUTBOX_FILE = 'outbox.jsonl';
	private const TIMEOUT_SECONDS = 3;
	private const DEFAULT_TAGS = 'starred';

	#[\Override]
	public function init(): void {
		$this->registerHook(Minz_HookType::EntriesFavorite, $this->onEntriesFavorite(...));
		$this->registerHook(Minz_HookType::FeedsAfterActualize, $this->onFeedsAfterActualize(...));
	}

	#[\Override]
	public function handleConfigureAction(): void {
		parent::handleConfigureAction();

		if (Minz_Request::isPost()) {
			$this->setUserConfigurationValue('bookmarks_url', rtrim(trim(Minz_Request::paramString('bookmarks_url', plaintext: true)), '/'));
			// The form never shows the stored token, so an empty field keeps it.
			$token = trim(Minz_Request::paramString('api_token', plaintext: true));
			if ($token !== '') {
				$this->setUserConfigurationValue('api_token', $token);
			}
			$this->setUserConfigurationValue('tags', trim(Minz_Request::paramString('tags', plaintext: true)));
			$this->setUserConfigurationValue('private', Minz_Request::paramBoolean('private'));
			$this->flushOutbox();
		}
	}

	public function bookmarksUrl(): string {
		return $this->getUserConfigurationString('bookmarks_url') ?? '';
	}

	public function hasApiToken(): bool {
		return $this->apiToken() !== '';
	}

	public function tags(): string {
		return $this->getUserConfigurationString('tags') ?? self::DEFAULT_TAGS;
	}

	public function isPrivate(): bool {
		return $this->getUserConfigurationBool('private') ?? false;
	}

	public function pendingCount(): int {
		return count($this->readOutboxLines());
	}

	/**
	 * Queues each newly starred entry with the current time, then tries to send the queue.
	 * The hook runs inside the request that stars the entry, so it must not throw.
	 * @param array<int|string> $ids
	 */
	public function onEntriesFavorite(array $ids, bool $is_favorite): void {
		if (!$is_favorite) {
			return;
		}
		try {
			$starredAt = date(DATE_ATOM);
			$entryDAO = FreshRSS_Factory::createEntryDao();
			$items = [];
			foreach ($ids as $id) {
				$entry = $entryDAO->searchById((string)$id);
				if ($entry === null) {
					Minz_Log::warning("BookmarksSync: starred entry {$id} not found");
					continue;
				}
				$item = self::itemFromEntry($entry, $starredAt);
				if ($item !== null) {
					$items[] = $item;
				}
			}
			$this->appendToOutbox($items);
			$this->flushOutbox();
		} catch (Throwable $e) {
			Minz_Log::error('BookmarksSync: ' . $e->getMessage());
		}
	}

	/**
	 * Retries queued items at the end of each refresh, so items queued while the
	 * bookmarks app was unreachable are sent with their original star time.
	 * @param array<FreshRSS_Feed> $feeds
	 */
	public function onFeedsAfterActualize(array $feeds, int $nbNewArticles): void {
		try {
			$this->flushOutbox();
		} catch (Throwable $e) {
			Minz_Log::error('BookmarksSync: ' . $e->getMessage());
		}
	}

	/** @return array{url:string,title:string,description:string,date_added:string}|null */
	private static function itemFromEntry(FreshRSS_Entry $entry, string $starredAt): ?array {
		// FreshRSS stores the link, title and feed name HTML-encoded.
		$url = htmlspecialchars_decode($entry->link(), ENT_QUOTES);
		if ($url === '') {
			Minz_Log::warning("BookmarksSync: starred entry {$entry->id()} has no link");
			return null;
		}
		$feed = $entry->feed();
		return [
			'url' => $url,
			'title' => mb_substr(htmlspecialchars_decode($entry->title(), ENT_QUOTES), 0, 200),
			'description' => $feed === null ? '' : 'via ' . htmlspecialchars_decode($feed->name(), ENT_QUOTES),
			'date_added' => $starredAt,
		];
	}

	private function apiToken(): string {
		return $this->getUserConfigurationString('api_token') ?? '';
	}

	private function outboxPath(): string {
		$dir = $this->getExtensionUserPath();
		if (!is_dir($dir)) {
			mkdir($dir, 0770, true);
		}
		return $dir . '/' . self::OUTBOX_FILE;
	}

	/** @param list<array<string,string>> $items */
	private function appendToOutbox(array $items): void {
		if ($items === []) {
			return;
		}
		$lines = '';
		foreach ($items as $item) {
			$lines .= json_encode($item, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR) . "\n";
		}
		file_put_contents($this->outboxPath(), $lines, FILE_APPEND | LOCK_EX);
	}

	/** @return list<string> */
	private function readOutboxLines(): array {
		$path = $this->outboxPath();
		if (!is_file($path)) {
			return [];
		}
		$lines = file($path, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
		return $lines === false ? [] : $lines;
	}

	/**
	 * Sends queued items in order. A sent item, or one the bookmarks app rejects
	 * as invalid (HTTP 400), leaves the queue. Any other failure stops the flush,
	 * so an unreachable server costs one timeout, not one per item.
	 */
	private function flushOutbox(): void {
		if ($this->bookmarksUrl() === '' || !$this->hasApiToken()) {
			return;
		}
		$handle = fopen($this->outboxPath(), 'c+');
		if ($handle === false) {
			Minz_Log::error('BookmarksSync: cannot open the outbox');
			return;
		}
		try {
			if (!flock($handle, LOCK_EX)) {
				return;
			}
			$content = stream_get_contents($handle);
			$lines = array_values(array_filter(explode("\n", $content === false ? '' : $content), static fn(string $line): bool => $line !== ''));
			if ($lines === []) {
				return;
			}

			$remaining = [];
			$stopped = false;
			foreach ($lines as $line) {
				if ($stopped) {
					$remaining[] = $line;
					continue;
				}
				$item = json_decode($line, true);
				if (!is_array($item) || !is_string($item['url'] ?? null)) {
					Minz_Log::warning('BookmarksSync: dropped an unreadable outbox line');
					continue;
				}
				[$status, $error] = $this->send($item);
				if ($status === 200 || $status === 201) {
					continue;
				}
				if ($status === 400) {
					Minz_Log::warning("BookmarksSync: bookmarks rejected {$item['url']}: {$error}");
					continue;
				}
				Minz_Log::warning("BookmarksSync: could not save {$item['url']}, will retry: HTTP {$status} {$error}");
				$remaining[] = $line;
				$stopped = true;
			}

			ftruncate($handle, 0);
			rewind($handle);
			if ($remaining !== []) {
				fwrite($handle, implode("\n", $remaining) . "\n");
			}
		} finally {
			flock($handle, LOCK_UN);
			fclose($handle);
		}
	}

	/**
	 * @param array<string,mixed> $item
	 * @return array{int,string} HTTP status (0 when no response) and error detail
	 */
	private function send(array $item): array {
		$tags = array_values(array_filter(array_map('trim', explode(',', $this->tags())), static fn(string $tag): bool => $tag !== ''));
		$payload = $item + [
			'tags' => $tags,
			'private' => $this->isPrivate(),
			'notify' => true,
		];

		$ch = curl_init($this->bookmarksUrl() . '/api/bookmarks/');
		curl_setopt_array($ch, [
			CURLOPT_POST => true,
			CURLOPT_POSTFIELDS => json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR),
			CURLOPT_HTTPHEADER => [
				'Content-Type: application/json',
				'Authorization: Token ' . $this->apiToken(),
			],
			CURLOPT_RETURNTRANSFER => true,
			CURLOPT_CONNECTTIMEOUT => self::TIMEOUT_SECONDS,
			CURLOPT_TIMEOUT => self::TIMEOUT_SECONDS,
		]);
		$body = curl_exec($ch);
		$status = (int)curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
		$error = $body === false ? curl_error($ch) : mb_substr((string)$body, 0, 200);
		return [$status, $error];
	}
}
