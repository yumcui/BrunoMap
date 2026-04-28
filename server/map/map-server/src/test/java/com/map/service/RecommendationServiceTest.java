package com.map.service;

import com.map.dto.EventCategoryDTO;
import com.map.dto.EventQueryDTO;
import com.map.dto.UserLikeDTO;
import com.map.entity.Event;
import com.map.service.impl.RecommendationServiceImpl;
import com.map.vo.UserProfileVO;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Captor;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertIterableEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class RecommendationServiceTest {

    @Mock
    private EventService eventService;

    @Mock
    private UserService userService;

    @InjectMocks
    private RecommendationServiceImpl recommendationService;

    @Captor
    private ArgumentCaptor<List<Integer>> eventIdsCaptor;

    @Test
    void scoringMath_prefersEventsWithStrongerPersonalMatch() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().category("Music").build();
        LocalDateTime now = LocalDateTime.now();

        Event musicMatch = event(101, "Music Match", now.plusDays(10), 20, 30);
        Event sportsEvent = event(102, "Sports Event", now.plusDays(10), 20, 30);

        when(eventService.fetchEvents(queryDTO)).thenReturn(List.of(musicMatch, sportsEvent));
        when(userService.getUserProfile("user-1")).thenReturn(UserProfileVO.builder()
            .likes(List.of(201))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-1")).thenReturn(List.of(
            new UserLikeDTO(201, now.minusDays(2))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(101, "Music"),
            category(102, "Sports"),
            category(201, "Music")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-1", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(List.of(101, 102), recommendations.stream().map(Event::getEventId).toList());

        verify(eventService).getCategoriesForEvents(eventIdsCaptor.capture());
        assertEquals(Set.of(101, 102, 201), Set.copyOf(eventIdsCaptor.getValue()));
    }

    @Test
    void timeDecay_prefersCategoriesFromRecentLikes() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event recentCategoryEvent = event(101, "Recent Preference", now.plusDays(5), 15, 15);
        Event oldCategoryEvent = event(102, "Old Preference", now.plusDays(5), 15, 15);

        when(eventService.fetchEvents(queryDTO)).thenReturn(List.of(recentCategoryEvent, oldCategoryEvent));
        when(userService.getUserProfile("user-2")).thenReturn(UserProfileVO.builder()
            .likes(List.of(201, 202))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-2")).thenReturn(List.of(
            new UserLikeDTO(201, now.minusDays(1)),
            new UserLikeDTO(202, now.minusDays(45))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(101, "Music"),
            category(102, "Talk"),
            category(201, "Music"),
            category(202, "Talk")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-2", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(List.of(101, 102), recommendations.stream().map(Event::getEventId).toList());
    }

    @Test
    void coldStart_returnsPopularityDrivenRecommendationsWithoutCategoryLookup() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event mostPopular = event(101, "Most Popular", now.plusDays(7), 60, 40);
        Event mediumPopular = event(102, "Medium Popular", now.plusDays(7), 25, 25);
        Event leastPopular = event(103, "Least Popular", now.plusDays(7), 3, 2);

        when(eventService.fetchEvents(queryDTO)).thenReturn(List.of(mostPopular, mediumPopular, leastPopular));
        when(userService.getUserProfile("cold-start-user")).thenReturn(UserProfileVO.builder()
            .likes(List.of())
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("cold-start-user")).thenReturn(List.of());

        List<Event> recommendations =
            recommendationService.fetchRecommendations("cold-start-user", queryDTO);

        assertEquals(3, recommendations.size());
        assertIterableEquals(
            List.of(101, 102, 103),
            recommendations.stream().map(Event::getEventId).toList()
        );
        verify(eventService, never()).getCategoriesForEvents(any());
    }

    @Test
    void recommendations_deduplicateRecurringSeriesByKeepingBestRankedOccurrence() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event earlierOccurrence = event(101, "Midday Mass", now.plusDays(1), 10, 10);
        earlierOccurrence.setSourceParentId(9001L);
        earlierOccurrence.setSourceEventId(7001L);
        Event strongerLaterOccurrence = event(102, "Midday Mass", now.plusDays(2), 90, 90);
        strongerLaterOccurrence.setSourceParentId(9001L);
        strongerLaterOccurrence.setSourceEventId(7001L);
        Event distinctEvent = event(103, "Jazz Night", now.plusDays(1), 25, 20);
        distinctEvent.setSourceEventId(7002L);

        when(eventService.fetchEvents(queryDTO)).thenReturn(
            List.of(earlierOccurrence, strongerLaterOccurrence, distinctEvent)
        );
        when(userService.getUserProfile("user-3")).thenReturn(UserProfileVO.builder()
            .likes(List.of(201))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-3")).thenReturn(List.of(
            new UserLikeDTO(201, now.minusDays(1))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(101, "Faith, Spirituality, Worship"),
            category(102, "Faith, Spirituality, Worship"),
            category(103, "Arts, Performance"),
            category(201, "Faith, Spirituality, Worship")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-3", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(
            List.of(102, 103),
            recommendations.stream().map(Event::getEventId).toList()
        );
    }

    @Test
    void recommendations_deduplicateSeriesWithoutParentUsingSyntheticContentKey() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event firstOccurrence = event(201, "Midday Mass", now.plusDays(1), 8, 8);
        firstOccurrence.setSourceEventId(325837L);
        firstOccurrence.setDescription("Join us for midday Mass at 51 Prospect Street.");

        Event strongerSecondOccurrence = event(202, "Midday Mass", now.plusDays(3), 70, 70);
        strongerSecondOccurrence.setSourceEventId(325838L);
        strongerSecondOccurrence.setDescription("Join us for midday Mass at 51 Prospect Street.");

        Event differentSeries = event(203, "CCV Office Hours", now.plusDays(1), 15, 12);
        differentSeries.setSourceEventId(410000L);
        differentSeries.setDescription("Drop in for computing support.");

        when(eventService.fetchEvents(queryDTO)).thenReturn(
            List.of(firstOccurrence, strongerSecondOccurrence, differentSeries)
        );
        when(userService.getUserProfile("user-4")).thenReturn(UserProfileVO.builder()
            .likes(List.of(301))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-4")).thenReturn(List.of(
            new UserLikeDTO(301, now.minusDays(1))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(201, "Faith, Spirituality, Worship"),
            category(202, "Faith, Spirituality, Worship"),
            category(203, "Student Clubs, Organizations & Activities"),
            category(301, "Faith, Spirituality, Worship")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-4", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(
            List.of(202, 203),
            recommendations.stream().map(Event::getEventId).toList()
        );
    }

    @Test
    void recommendations_preferSyntheticKeyOverChangingParentIds() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event firstExhibit = event(
            301,
            "Exhibit | Divine Afterlife: Burials and Religion in Ancient Egypt",
            now.plusDays(1).withHour(9).withMinute(0),
            5,
            5
        );
        firstExhibit.setSourceParentId(330646L);
        firstExhibit.setSourceEventId(330763L);
        firstExhibit.setLocation("Rhode Island Hall");
        firstExhibit.setDescription("Shared exhibit description");

        Event strongerSecondExhibit = event(
            302,
            "Exhibit | Divine Afterlife: Burials and Religion in Ancient Egypt",
            now.plusDays(3).withHour(9).withMinute(0),
            40,
            40
        );
        strongerSecondExhibit.setSourceParentId(330648L);
        strongerSecondExhibit.setSourceEventId(330765L);
        strongerSecondExhibit.setLocation("Rhode Island Hall");
        strongerSecondExhibit.setDescription("Shared exhibit description");

        Event distinctEvent = event(303, "Jazz Night", now.plusDays(1), 20, 20);
        distinctEvent.setSourceEventId(8001L);

        when(eventService.fetchEvents(queryDTO)).thenReturn(
            List.of(firstExhibit, strongerSecondExhibit, distinctEvent)
        );
        when(userService.getUserProfile("user-5")).thenReturn(UserProfileVO.builder()
            .likes(List.of(401))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-5")).thenReturn(List.of(
            new UserLikeDTO(401, now.minusDays(1))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(301, "Arts, Performance"),
            category(302, "Arts, Performance"),
            category(303, "Arts, Performance"),
            category(401, "Arts, Performance")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-5", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(
            List.of(302, 303),
            recommendations.stream().map(Event::getEventId).toList()
        );
    }

    @Test
    void recommendations_deduplicateSplitHourOccurrencesOfSameSeries() throws Exception {
        EventQueryDTO queryDTO = EventQueryDTO.builder().build();
        LocalDateTime now = LocalDateTime.now();

        Event morningSlot = event(
            401,
            "1776 Across the Americas: A Hemispheric History from the Collections of the John Carter Brown Library",
            now.plusDays(1).withHour(10).withMinute(0),
            5,
            5
        );
        morningSlot.setLocation("94 George Street");
        morningSlot.setDescription("Shared exhibition description");
        morningSlot.setSourceEventId(326548L);

        Event strongerAfternoonSlot = event(
            402,
            "1776 Across the Americas: A Hemispheric History from the Collections of the John Carter Brown Library",
            now.plusDays(2).withHour(14).withMinute(0),
            20,
            20
        );
        strongerAfternoonSlot.setLocation("94 George Street");
        strongerAfternoonSlot.setDescription("Shared exhibition description");
        strongerAfternoonSlot.setSourceEventId(326781L);

        Event distinctEvent = event(403, "Jazz Night", now.plusDays(1), 10, 10);
        distinctEvent.setSourceEventId(9001L);

        when(eventService.fetchEvents(queryDTO)).thenReturn(
            List.of(morningSlot, strongerAfternoonSlot, distinctEvent)
        );
        when(userService.getUserProfile("user-6")).thenReturn(UserProfileVO.builder()
            .likes(List.of(501))
            .bookmarks(List.of())
            .build());
        when(userService.getUserLikeEntries("user-6")).thenReturn(List.of(
            new UserLikeDTO(501, now.minusDays(1))
        ));
        when(eventService.getCategoriesForEvents(any())).thenReturn(List.of(
            category(401, "Arts, Performance"),
            category(402, "Arts, Performance"),
            category(403, "Arts, Performance"),
            category(501, "Arts, Performance")
        ));

        List<Event> recommendations = recommendationService.fetchRecommendations("user-6", queryDTO);

        assertEquals(2, recommendations.size());
        assertIterableEquals(
            List.of(402, 403),
            recommendations.stream().map(Event::getEventId).toList()
        );
    }

    private Event event(
        int eventId,
        String name,
        LocalDateTime startTime,
        int likedCount,
        int viewedCount
    ) {
        return Event.builder()
            .eventId(eventId)
            .name(name)
            .startTime(startTime)
            .endTime(startTime.plusHours(2))
            .location("Campus")
            .description(name + " description")
            .likedCount(likedCount)
            .viewedCount(viewedCount)
            .trendingScore(0.0)
            .build();
    }

    private EventCategoryDTO category(int eventId, String categoryName) {
        EventCategoryDTO dto = new EventCategoryDTO();
        dto.setEventId(eventId);
        dto.setCategoryName(categoryName);
        return dto;
    }
}
